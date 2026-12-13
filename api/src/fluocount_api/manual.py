"""Cellules ajoutées à la main : leur forme, et leur mesure comme celle des cellules détectées."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict
from typing import Any

import numpy as np
from fluocount.pipeline.measure import contour_mask, measure_cells
from fluocount.pipeline.register import common_field
from skimage.measure import points_in_poly

from .models import Cell, Pair
from .storage import open_plane

MIN_AREA_PX = 10


def contains(contour: Sequence[Any], x: float, y: float) -> bool:
    return bool(points_in_poly([(x, y)], contour)[0])  # type: ignore[no-untyped-call]


def shape_at(pair: Pair, x: float, y: float, diameter: float) -> list[Any]:
    """La tache verte ou la cellule écartée qui se trouve là ; sinon, un cercle."""
    for contour in [*pair.result.get("green_spots", []), *pair.result.get("excluded_contours", [])]:
        if contains(contour, x, y):
            return list(contour)
    angles = np.linspace(0, 2 * np.pi, 32, endpoint=False)
    radius = diameter / 2
    return [[round(x + radius * np.cos(a), 1), round(y + radius * np.sin(a), 1)] for a in angles]


def measure_shape(pair: Pair, contour: Sequence[Any], label: int) -> Cell | None:
    """None si presque rien de la forme n'est visible dans les deux images."""
    labels = np.where(contour_mask(contour, (pair.height, pair.width)), label, 0).astype(np.int32)
    shift = pair.result.get("shift") or {"dy": 0, "dx": 0}
    gris_field, fluo_field = common_field(labels.shape, shift["dy"], shift["dx"])
    fluo = np.asarray(open_plane(pair, "fluo"))
    measured = measure_cells(
        labels, fluo, gris_field, fluo_field, pair.background or 0.0, pair.result.get("pixel_um")
    )
    if not measured or measured[0].area_px < MIN_AREA_PX:
        return None
    values = asdict(measured[0])
    values.pop("auto_state")
    return Cell(pair_id=pair.id, owner_id=pair.owner_id, added=True, **values)
