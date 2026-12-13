"""Mesures par cellule sur les valeurs brutes de la fluo, et contours pour l'affichage."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import numpy.typing as npt
from scipy import ndimage, stats
from skimage.draw import polygon2mask
from skimage.measure import approximate_polygon, find_contours, label, regionprops

from .segment import Labels

BACKGROUND_MARGIN_PX = 5
MIN_BACKGROUND_FRACTION = 0.01
CORE_DEPTH = 0.4  # part de l'épaisseur de la cellule ignorée sur son pourtour
SPOT_RATIO = 2.0
SPOT_MIN_AREA_PX = 50


@dataclass
class Cell:
    """Coordonnées en pixels de l'image en gris."""

    label: int
    centroid_x: float
    centroid_y: float
    area_px: int
    area_um2: float | None
    mean_fluo: float
    core_fluo: float  # moyenne au cœur de la cellule : c'est elle qui est comparée au seuil
    integrated_fluo: float
    median_fluo: float
    p90_fluo: float
    contour: list[list[float]]  # [[x, y], …]
    auto_state: str | None = None  # "pos", "neg" ou None si aucun seuil n'est calculable
    manual_state: str | None = None


def background(
    fluo: npt.NDArray[Any], labels: Labels, ignored: npt.NDArray[np.bool_] | None = None
) -> tuple[float, bool]:
    """Fluo hors des cellules (élargies de 5 px). Le booléen dit si la valeur est fiable.

    Moyenne sans les 10 % de pixels les plus sombres et les plus clairs : aussi peu sensible aux
    poussières que la médiane, mais sans ses sauts d'un niveau entier sur les images 8 bits.
    """
    outside = np.ones(fluo.shape, dtype=bool)
    if labels.any():
        outside = ndimage.distance_transform_edt(labels == 0) > BACKGROUND_MARGIN_PX
    if ignored is not None:
        outside &= ~ignored
    if outside.mean() >= MIN_BACKGROUND_FRACTION:
        return float(stats.trim_mean(fluo[outside], 0.1)), True
    return float(np.percentile(fluo, 1)), False  # champ confluent : approximation


def _contour(mask: npt.NDArray[np.bool_], top: int, left: int) -> list[list[float]]:
    outline = max(find_contours(np.pad(mask, 1).astype(np.float32), 0.5), key=len)
    simple = approximate_polygon(outline, tolerance=0.75)
    return [[round(float(x) - 1 + left, 1), round(float(y) - 1 + top, 1)] for y, x in simple]


def core_mean(values: npt.NDArray[Any], mask: npt.NDArray[np.bool_]) -> float:
    """Intensité moyenne au cœur de la cellule, sans son pourtour.

    Une voisine très brillante éclaire le bord d'une cellule négative, et la moyenne complète la
    confond alors avec une cellule faiblement fluorescente. `values` et `mask` ont la même forme.
    """
    depth = ndimage.distance_transform_edt(np.pad(mask, 1))[1:-1, 1:-1]
    return float(values[depth >= CORE_DEPTH * depth.max()].mean())


def contour_mask(contour: Sequence[Sequence[float]], shape: tuple[int, int]) -> npt.NDArray[np.bool_]:
    """Pixels à l'intérieur d'un contour [[x, y], …]."""
    return np.asarray(polygon2mask(shape, np.asarray(contour)[:, ::-1]), dtype=bool)


def green_spots(
    fluo: npt.NDArray[Any], labels: Labels, background_value: float, top: int, left: int
) -> list[list[list[float]]]:
    """Contours des taches vertes qui ne touchent aucune cellule : petites cellules rondes ou débris.

    Elles sont proposées à l'écran, jamais comptées d'office : seul un œil exercé peut trancher.
    """
    if background_value <= 0:
        return []
    blobs = label(ndimage.gaussian_filter(fluo.astype(np.float32), 1.0) > SPOT_RATIO * background_value)
    touched = np.unique(blobs[labels > 0])
    return [
        _contour(r.image, r.bbox[0] + top, r.bbox[1] + left)
        for r in regionprops(blobs)
        if r.area >= SPOT_MIN_AREA_PX and r.label not in touched
    ]


def excluded_contours(all_labels: Labels, kept: Labels) -> list[list[list[float]]]:
    """Contours des cellules détectées mais non comptées (bord, barre d'échelle, débris)."""
    removed = np.where(kept > 0, 0, all_labels)
    return [_contour(r.image, r.bbox[0], r.bbox[1]) for r in regionprops(removed)]


def measure_cells(
    labels: Labels,
    fluo: npt.NDArray[Any],
    gris_field: tuple[slice, slice],
    fluo_field: tuple[slice, slice],
    background_value: float,
    pixel_um: float | None,
) -> list[Cell]:
    cells: list[Cell] = []
    top, left = gris_field[0].start, gris_field[1].start
    visible = labels[gris_field]
    for region in regionprops(visible, intensity_image=fluo[fluo_field]):
        values = region.image_intensity[region.image].astype(np.float64)
        y, x = region.centroid
        area = int(region.area)
        cells.append(Cell(
            label=int(region.label), centroid_x=round(x + left, 2), centroid_y=round(y + top, 2),
            area_px=area, area_um2=round(area * pixel_um**2, 3) if pixel_um else None,
            mean_fluo=float(values.mean()), core_fluo=core_mean(region.image_intensity, region.image),
            integrated_fluo=float(values.sum() - background_value * area),
            median_fluo=float(np.median(values)), p90_fluo=float(np.percentile(values, 90)),
            contour=_contour(region.image, region.bbox[0] + top, region.bbox[1] + left),
        ))  # fmt: skip
    return cells


def signal_outside_cells(
    fluo: npt.NDArray[Any], labels: Labels, threshold: float, min_area: float
) -> tuple[int, float]:
    """Fluorescence qui n'appartient à aucune cellule détectée.

    Retourne le nombre de taches isolées de la taille d'une cellule, et la part de la surface
    fluorescente hors des cellules (qui repère aussi une cellule manquée au milieu d'un amas).
    C'est le signe de cellules manquées sur le gris, d'une mauvaise paire ou d'un décalage : dans
    les trois cas le pourcentage serait faux.
    """
    bright = ndimage.gaussian_filter(fluo.astype(np.float32), 2.0) > threshold
    total = int(bright.sum())
    if total < min_area:
        return 0, 0.0
    blobs = label(bright)
    n = int(blobs.max())
    areas = np.bincount(blobs.ravel(), minlength=n + 1)
    touched = np.bincount(blobs[labels > 0], minlength=n + 1) > 0
    isolated = (areas >= min_area) & ~touched
    isolated[0] = False
    near = ndimage.distance_transform_edt(labels == 0) <= BACKGROUND_MARGIN_PX
    return int(isolated.sum()), float((bright & ~near).sum() / total)
