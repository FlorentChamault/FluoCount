"""Recalage gris ↔ fluo.

Les deux images ne se ressemblent pas (la fluo ne montre qu'une partie des cellules) : une
corrélation de phase isolée peut proposer un décalage faux, parfois de plusieurs centaines de
pixels. On calcule donc deux estimations indépendantes, sur les pixels bruts et sur les contours,
et on n'applique le décalage que si elles concordent. Sinon : aucun décalage, et on le dit.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import numpy.typing as npt
from scipy import ndimage
from skimage.registration import phase_cross_correlation

from .errors import Warn

AGREEMENT_PX = 5


@dataclass
class Registration:
    """Le pixel (y, x) du gris correspond au pixel (y + dy, x + dx) de la fluo."""

    dy: int
    dx: int
    status: str  # "applique", "inutile", "non_fiable", "trop_grand", "manuel", "desactive"
    warnings: list[Warn] = field(default_factory=list)


def _edges(data: npt.NDArray[Any]) -> npt.NDArray[np.float32]:
    gradient = ndimage.gaussian_gradient_magnitude(data.astype(np.float32), 2.0)
    gradient = np.minimum(gradient, np.percentile(gradient, 99))  # bride les débris très brillants
    spread = float(gradient.std())
    centred = gradient - gradient.mean()
    return np.asarray(centred / spread if spread > 0 else centred, dtype=np.float32)


def estimate_shift(gris: npt.NDArray[Any], fluo: npt.NDArray[Any]) -> tuple[int, int] | None:
    """Décalage (dy, dx) de la fluo par rapport au gris, ou None si l'estimation n'est pas fiable."""
    if gris.min() == gris.max() or fluo.min() == fluo.max():
        return None
    on_edges = phase_cross_correlation(_edges(gris), _edges(fluo), normalization=None)[0]
    on_pixels = phase_cross_correlation(gris.astype(np.float32), fluo.astype(np.float32))[0]
    if np.abs(on_edges - on_pixels).max() > AGREEMENT_PX:
        return None
    # skimage donne le déplacement qui ramène la fluo sur le gris, d'où le signe.
    return -round(float(on_edges[0])), -round(float(on_edges[1]))


def register(gris: npt.NDArray[Any], fluo: npt.NDArray[Any], max_shift_px: int = 50) -> Registration:
    shift = estimate_shift(gris, fluo)
    if shift is None:
        return Registration(0, 0, "non_fiable", [Warn(
            "recalage_non_fiable",
            "L'alignement automatique n'est pas fiable sur ce champ (souvent parce que peu de "
            "cellules sont fluorescentes) : aucun décalage n'a été appliqué. Vérifiez sur "
            "l'image superposée que la fluo tombe bien sur les cellules.",
        )])  # fmt: skip
    dy, dx = shift
    size = max(abs(dy), abs(dx))
    if size > max_shift_px:
        return Registration(0, 0, "trop_grand", [Warn(
            "paire_mal_appariee",
            f"Paire probablement mal appariée : décalage estimé de {size} px (maximum accepté : "
            f"{max_shift_px} px). Aucun décalage n'a été appliqué.",
        )])  # fmt: skip
    return Registration(dy, dx, "applique" if size else "inutile")


def common_field(shape: tuple[int, int], dy: int, dx: int) -> tuple[tuple[slice, slice], tuple[slice, slice]]:
    """Découpes (gris, fluo) de la zone vue par les deux images.

    Déplacer la fenêtre de lecture, plutôt que l'image, évite toute interpolation : les
    intensités mesurées restent exactement celles du fichier.
    """
    height, width = shape
    gris = (
        slice(max(0, -dy), min(height, height - dy)),
        slice(max(0, -dx), min(width, width - dx)),
    )
    fluo = (slice(max(0, dy), min(height, height + dy)), slice(max(0, dx), min(width, width + dx)))
    return gris, fluo
