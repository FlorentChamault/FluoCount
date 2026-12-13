import uuid

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from ..access import ACTIVE, owned, refuse_if_running
from ..config import get_settings
from ..models import Job, Pair, Project
from ..params import ProjectParams
from ..queue import fail_stale, finish
from ..results import is_stale
from ..schemas import JobIn, JobOut
from ..security import CurrentUser, Db

router = APIRouter(tags=["analyses"])


@router.post("/projects/{project_id}/jobs", status_code=201)
def start_job(project_id: uuid.UUID, body: JobIn, db: Db, user: CurrentUser) -> JobOut:
    """Sans liste de paires : analyse ce qui ne l'est pas encore, ou plus avec les bons réglages."""
    project = owned(db, Project, project_id, user, lock=True)
    refuse_if_running(db, project.id)
    params = ProjectParams.model_validate(project.params)
    pairs = list(db.scalars(select(Pair).where(Pair.project_id == project.id).order_by(Pair.created_at)))
    if body.pair_ids is not None:
        wanted = set(body.pair_ids)
        pairs = [p for p in pairs if p.id in wanted]
    else:
        pairs = [p for p in pairs if p.analyzed_params is None or is_stale(p, params)]
    if not pairs:
        raise HTTPException(409, "Toutes les paires sont déjà analysées avec ces réglages.")
    limit = get_settings().max_pairs_per_job
    if len(pairs) > limit:
        raise HTTPException(422, f"Maximum {limit} paires par analyse.")
    job = Job(
        owner_id=user.id, project_id=project.id, pair_ids=[str(p.id) for p in pairs],
        params=params.detection().model_dump(),
    )  # fmt: skip
    db.add(job)
    for pair in pairs:
        pair.status, pair.error = "queued", None
    db.commit()
    return JobOut.model_validate(job)


@router.get("/jobs/{job_id}")
def get_job(job_id: uuid.UUID, db: Db, user: CurrentUser) -> JobOut:
    fail_stale(db)
    return JobOut.model_validate(owned(db, Job, job_id, user))


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: uuid.UUID, db: Db, user: CurrentUser) -> JobOut:
    job = owned(db, Job, job_id, user, lock=True)
    if job.status in ACTIVE:
        finish(db, job, "cancelled", "Analyse arrêtée")
    return JobOut.model_validate(job)
