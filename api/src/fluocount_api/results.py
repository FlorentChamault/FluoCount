"""Comptages : toujours recalculés à partir des intensités, du seuil du projet et des corrections."""

from __future__ import annotations

import statistics
import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from typing import Any, Literal, cast

import numpy as np
from fluocount.pipeline.classify import ThresholdParams, classify, exact_otsu
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Cell, Pair
from .params import ProjectParams


@dataclass
class Counts:
    total: int | None = None
    positives: int | None = None
    pct: float | None = None
    threshold: float | None = None
    otsu_threshold: float | None = None
    corrections: int = 0
    warnings: list[dict[str, Any]] = field(default_factory=list)


def count(
    cells: Sequence[tuple[float, str | None, bool]], background: float, params: ThresholdParams
) -> Counts:
    """`cells` : (intensité, correction, ajoutée à la main). Une correction prime sur le seuil."""
    kept = [(mean, manual) for mean, manual, _ in cells if manual != "deleted"]
    means = [mean for mean, _ in kept]
    outcome = classify(means, background, params)
    result = Counts(
        total=len(kept),
        threshold=outcome.threshold,
        corrections=sum(manual is not None or added for _, manual, added in cells),
        warnings=[asdict(w) for w in outcome.warnings],
    )
    if len(set(means)) > 1:
        result.otsu_threshold = exact_otsu(np.asarray(means, dtype=np.float64))
    if outcome.positive is not None:
        result.positives = sum(
            manual == "pos" or (manual is None and auto)
            for (_, manual), auto in zip(kept, outcome.positive, strict=True)
        )
        result.pct = 100 * result.positives / len(kept) if kept else None
    return result


def count_pairs(db: Session, pairs: Sequence[Pair], params: ProjectParams) -> dict[uuid.UUID, Counts]:
    done = [p for p in pairs if p.analyzed_params is not None]
    cells: dict[uuid.UUID, list[tuple[float, str | None, bool]]] = defaultdict(list)
    rows = db.execute(
        select(Cell.pair_id, Cell.core_fluo, Cell.manual_state, Cell.added).where(
            Cell.pair_id.in_([p.id for p in done])
        )
    )
    for pair_id, core, manual, added in rows:
        cells[pair_id].append((core, manual, added))
    return {
        p.id: count(cells[p.id], p.background or 0.0, params.threshold()) if p in done else Counts()
        for p in pairs
    }


def is_stale(pair: Pair, params: ProjectParams) -> bool:
    """Vrai si la paire a été analysée avec d'autres réglages de détection que ceux du projet."""
    return pair.analyzed_params is not None and pair.analyzed_params != params.detection().model_dump()


def condition_summary(counts: Sequence[Counts]) -> dict[str, Any]:
    usable = [c for c in counts if c.pct is not None]
    values = [c.pct for c in usable if c.pct is not None]
    return {
        "n_pairs": len(usable),
        "mean_pct": statistics.fmean(values) if values else None,
        "sd_pct": statistics.stdev(values) if len(values) > 1 else None,
        "total": sum(c.total or 0 for c in usable),
        "positives": sum(c.positives or 0 for c in usable),
    }


def cell_state(
    manual: str | None, core: float, threshold: float | None
) -> Literal["pos", "neg", "deleted"] | None:
    """Une correction prime sur le seuil ; None si aucun seuil n'a pu être calculé."""
    if manual is not None:
        return cast(Literal["pos", "neg", "deleted"], manual)
    if threshold is None:
        return None
    return "pos" if core > threshold else "neg"


def stale_warnings(pairs: Sequence[Pair], params: ProjectParams) -> list[str]:
    stale = sum(is_stale(p, params) for p in pairs)
    if not stale:
        return []
    return [
        f"{stale} paire(s) analysée(s) avec d'autres réglages que ceux du projet : relancez l'analyse "
        "pour que toutes les conditions soient comparables."
    ]


def imaging_warnings(infos: Sequence[dict[str, Any]]) -> list[str]:
    """`infos` : celles des images fluo dont on compare les pourcentages."""
    messages = []
    for key, label in (
        ("exposure_ms", "temps de pose"),
        ("lighting", "éclairage"),
        ("objective", "objectif"),
    ):
        values = {str(info[key]) for info in infos if info.get(key) is not None}
        if len(values) > 1:
            messages.append(
                f"Les images fluo n'ont pas toutes le même {label} ({', '.join(sorted(values))}) : "
                "leurs pourcentages ne sont pas comparables."
            )
    return messages
