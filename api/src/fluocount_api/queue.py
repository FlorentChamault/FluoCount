"""File d'attente dans Postgres : pas de Redis, `FOR UPDATE SKIP LOCKED` suffit."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .config import get_settings
from .models import Job, Pair


def claim_next(db: Session) -> Job | None:
    """Prend le plus ancien job en attente. Deux workers ne peuvent pas prendre le même."""
    job = db.scalar(
        select(Job)
        .where(Job.status == "queued")
        .order_by(Job.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if job is not None:
        job.status = "running"
        job.started_at = job.heartbeat_at = datetime.now(UTC)
        job.message = "Démarrage"
    db.commit()
    return job


def finish(db: Session, job: Job, status: str, message: str) -> None:
    """Termine un job et libère les paires qu'il n'a pas traitées."""
    job.status, job.message, job.finished_at = status, message, datetime.now(UTC)
    if status == "done":
        job.progress = 100
    leftovers = select(Pair).where(Pair.id.in_(job.pair_ids), Pair.status.in_(("queued", "running")))
    for pair in db.scalars(leftovers):
        pair.status = "done" if pair.analyzed_params is not None else "new"
    db.commit()


def fail_stale(db: Session) -> None:
    limit = datetime.now(UTC) - timedelta(minutes=get_settings().stale_job_minutes)
    for job in db.scalars(select(Job).where(Job.status == "running", Job.heartbeat_at < limit)):
        finish(db, job, "failed", "L'analyse s'est interrompue sans prévenir. Relancez-la.")


def heartbeat(db: Session, job: Job) -> bool:
    """Signale que le job avance. Retourne False s'il a été annulé entre-temps."""
    result = db.execute(
        update(Job).where(Job.id == job.id, Job.status == "running").values(heartbeat_at=datetime.now(UTC))
    )
    db.commit()
    return bool(result.rowcount)  # type: ignore[attr-defined]
