"""Traite un job, puis s'arrête : `python -m fluocount_worker.run_job <id>`.

Le modèle n'est chargé qu'une fois pour tout le lot, et sa mémoire (environ 3 Go) est rendue à la
machine dès la fin. Ce point d'entrée servira tel quel aux conteneurs éphémères du jalon M2.
"""

from __future__ import annotations

import logging
import sys
import uuid
from collections.abc import Callable
from dataclasses import asdict

import numpy as np
from fluocount import __version__
from fluocount.pipeline.errors import FluoCountError
from fluocount.pipeline.measure import excluded_contours
from fluocount.pipeline.run import PairResult, analyze_pair
from fluocount.pipeline.segment import Segmenter
from fluocount_api.db import session_factory
from fluocount_api.manual import measure_shape
from fluocount_api.models import Cell, ImageFile, Job, Pair
from fluocount_api.params import DetectionParams, to_analysis_params
from fluocount_api.queue import finish, heartbeat
from fluocount_api.storage import load_for_pair, pair_dir
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

log = logging.getLogger("fluocount.worker")
# Avertissements liés au seuil : l'API les recalcule, car le seuil peut changer après l'analyse.
THRESHOLD_WARNINGS = {"fond_nul", "otsu_impossible", "otsu_peu_separe"}


class Cancelled(Exception):
    """Le job a été arrêté, ou le projet supprimé, pendant le calcul."""


def transfer_corrections(db: Session, pair: Pair, result: PairResult) -> int:
    """Reporte les corrections manuelles sur la cellule trouvée au même endroit. Retourne les perdues."""
    lost = 0
    corrected = select(Cell).where(Cell.pair_id == pair.id, Cell.manual_state.is_not(None), ~Cell.added)
    by_label = {c.label: c for c in result.cells}
    for old in db.scalars(corrected):
        target = by_label.get(int(result.labels[round(old.centroid_y), round(old.centroid_x)]))
        if target is None:
            lost += 1
        else:
            target.manual_state = old.manual_state
    return lost


def save_result(db: Session, pair: Pair, result: PairResult, params: DetectionParams) -> None:
    lost = transfer_corrections(db, pair, result)
    added = select(Cell.contour, Cell.centroid_x, Cell.centroid_y, Cell.manual_state)
    by_hand = list(db.execute(added.where(Cell.pair_id == pair.id, Cell.added).order_by(Cell.label)))
    warnings = [asdict(w) for w in result.warnings if w.code not in THRESHOLD_WARNINGS]
    if lost:
        message = f"{lost} correction(s) manuelle(s) n'ont pas pu être reportées sur la nouvelle analyse."
        warnings.append({"code": "corrections_perdues", "message": message})
    db.execute(delete(Cell).where(Cell.pair_id == pair.id))
    for cell in result.cells:
        values = asdict(cell)
        values.pop("auto_state")  # déduit du seuil à la lecture
        db.add(Cell(pair_id=pair.id, owner_id=pair.owner_id, **values))
    pair.background = result.background
    pair.status, pair.error = "done", None
    pair.analyzed_params = params.model_dump()
    pair.result = {
        "warnings": warnings,
        "shift": {
            "dy": result.registration.dy,
            "dx": result.registration.dx,
            "status": result.registration.status,
        },
        "excluded": result.excluded,
        "excluded_contours": excluded_contours(result.all_labels, result.labels),
        "green_spots": result.green_spots,
        "pixel_um": result.pixel_um,
        "quality": {
            "sharpness_gris": result.sharpness_gris,
            "sharpness_fluo": result.sharpness_fluo,
            "saturation": result.saturation,
            "texture_outside": result.texture_outside,
        },
        "timings_s": result.timings_s,
        "versions": {"fluocount": __version__, "model": result.model},
    }
    # Les cellules ajoutées à la main restent, sauf si l'analyse trouve désormais une cellule ici.
    label = len(result.cells)
    for contour, x, y, manual_state in by_hand:
        if result.labels[round(y), round(x)] == 0:
            kept = measure_shape(pair, contour, label + 1)
            if kept is not None:
                label += 1
                kept.manual_state = manual_state
                db.add(kept)
    np.savez_compressed(pair_dir(pair) / "labels.npz", labels=result.labels)


def run_job(db: Session, job: Job, get_segmenter: Callable[[], Segmenter]) -> None:
    params = DetectionParams.model_validate(job.params)
    n = len(job.pair_ids)

    def report(progress: float, message: str) -> None:
        if not heartbeat(db, job):
            raise Cancelled
        job.progress, job.message = round(100 * progress / n), message
        db.commit()

    report(0, "Chargement du modèle")
    segmenter = get_segmenter()
    failures = 0
    for index, pair_id in enumerate(job.pair_ids):
        pair = db.get(Pair, uuid.UUID(pair_id))
        if pair is None:
            continue
        prefix = f"Paire {index + 1} sur {n}"
        report(index, prefix)
        pair.status = "running"
        db.commit()
        try:
            gris = load_for_pair(db.get_one(ImageFile, pair.gris_file_id), "gris", pair.gris_channel)
            fluo = load_for_pair(db.get_one(ImageFile, pair.fluo_file_id), "fluo", pair.fluo_channel)

            def step(name: str, index: int = index, prefix: str = prefix) -> None:
                report(index + 0.1, f"{prefix} : {name[0].lower()}{name[1:]}")

            result = analyze_pair(gris, fluo, segmenter, to_analysis_params(params), step)
            if not heartbeat(db, job):
                raise Cancelled
            save_result(db, pair, result, params)
            db.commit()
        except FluoCountError as error:
            db.rollback()
            pair.status, pair.error = "failed", str(error)
            db.commit()
            failures += 1
        except Cancelled:
            raise
        except Exception:  # une paire défectueuse ne doit pas faire perdre le reste du lot
            log.exception("Paire %s", pair_id)
            db.rollback()
            pair.status, pair.error = "failed", "Erreur inattendue pendant l'analyse de cette paire."
            db.commit()
            failures += 1
    db.refresh(job)
    if job.status != "running":
        raise Cancelled
    if failures == n:
        finish(db, job, "failed", "Aucune paire n'a pu être analysée.")
    else:
        finish(db, job, "done", f"Terminé, {failures} paire(s) en erreur" if failures else "Terminé")


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    def cellpose() -> Segmenter:
        from fluocount.pipeline.segment import CellposeSegmenter

        return CellposeSegmenter()

    with session_factory()() as db:
        job = db.get(Job, uuid.UUID(sys.argv[1]))
        if job is None or job.status != "running":
            return 0
        try:
            run_job(db, job, cellpose)
        except Cancelled:
            log.info("Job %s arrêté", job.id)
        except FluoCountError as error:
            db.rollback()
            finish(db, job, "failed", str(error))
    return 0


if __name__ == "__main__":
    sys.exit(main())
