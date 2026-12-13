"""Mode « pool » : un processus léger surveille la file et lance chaque job dans un processus à part."""

from __future__ import annotations

import logging
import signal
import subprocess
import sys
import time
import uuid
from types import FrameType

from fluocount_api.db import session_factory
from fluocount_api.models import Job
from fluocount_api.queue import claim_next, fail_stale, finish, heartbeat
from sqlalchemy.exc import OperationalError

log = logging.getLogger("fluocount.worker")
POLL_S = 2
stopping = False


def _stop(_signal: int, _frame: FrameType | None) -> None:
    global stopping
    stopping = True


def supervise(job_id: uuid.UUID) -> None:
    """Suit le processus de calcul : battement de cœur, annulation, arrêt brutal (mémoire…)."""
    child = subprocess.Popen([sys.executable, "-m", "fluocount_worker.run_job", str(job_id)])
    while child.poll() is None:
        time.sleep(POLL_S)
        with session_factory()() as db:
            job = db.get(Job, job_id)
            alive = job is not None and heartbeat(db, job)
            # Terminé normalement : on laisse le processus se fermer. Annulé ou supprimé : on le coupe.
            if stopping or job is None or (not alive and job.status == "cancelled"):
                child.terminate()
                child.wait(timeout=30)
    with session_factory()() as db:
        job = db.get(Job, job_id)
        if job is not None and job.status == "running":
            log.error("Job %s interrompu, code %s", job_id, child.returncode)
            reason = (
                "Le serveur a été redémarré pendant l'analyse. Relancez-la."
                if stopping
                else "L'analyse s'est arrêtée brutalement, sans doute par manque de mémoire. Relancez-la "
                "avec moins de paires, ou vérifiez le diamètre."
            )
            finish(db, job, "failed", reason)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    log.info("En attente d'analyses")
    while not stopping:
        try:
            with session_factory()() as db:
                fail_stale(db)
                job = claim_next(db)
                job_id = job.id if job else None
            if job_id is not None:
                log.info("Job %s", job_id)
                supervise(job_id)
                continue
        except OperationalError:
            log.warning("Base de données injoignable, nouvel essai")
        time.sleep(POLL_S)


if __name__ == "__main__":
    main()
