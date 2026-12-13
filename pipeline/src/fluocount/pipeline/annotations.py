"""Barre d'échelle et légende incrustées dans l'image par le logiciel du microscope.

Ces pixels blancs ne sont pas du signal. Sans traitement, ils faussent la fluorescence mesurée et
surtout l'alignement : la barre est au même endroit dans les deux images, donc le calcul se cale sur
elle et conclut à tort à un décalage nul.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import numpy.typing as npt
from scipy import ndimage

MIN_BAR_FRACTION = 0.05  # longueur minimale de la barre, en part de la largeur de l'image
MAX_BAR_THICKNESS_PX = 30
MARGIN_PX = 4


@dataclass(frozen=True)
class ScaleBar:
    region: tuple[slice, slice]  # rectangle à ignorer : barre, légende et marge
    length_px: int

    def mask(self, shape: tuple[int, int]) -> npt.NDArray[np.bool_]:
        mask = np.zeros(shape, dtype=bool)
        mask[self.region] = True
        return mask


def find_scale_bar(channels: npt.NDArray[Any]) -> ScaleBar | None:
    """Cherche un rectangle plein, blanc pur, long et mince. `channels` est en (C, Y, X)."""
    if channels.dtype != np.uint8:
        return None  # les logiciels n'incrustent l'échelle que dans leurs exports 8 bits
    white = (channels == 255).all(axis=0)
    height, width = white.shape
    components, _ = ndimage.label(white)
    boxes = ndimage.find_objects(components)
    for index, box in enumerate(boxes, start=1):
        rows, columns = box
        thickness, length = rows.stop - rows.start, columns.stop - columns.start
        if length < MIN_BAR_FRACTION * width or not 2 <= thickness <= MAX_BAR_THICKNESS_PX:
            continue
        if length < 8 * thickness or (components[box] == index).mean() < 0.98:
            continue
        # La légende (« 400 um ») est juste au-dessus ou au-dessous, dans la largeur de la barre.
        reach = max(6 * thickness, 25)
        near = (slice(max(0, rows.start - reach), min(height, rows.stop + reach)), columns)
        lines = np.flatnonzero(white[near].any(axis=1)) + near[0].start
        region = (
            slice(max(0, int(lines.min()) - MARGIN_PX), min(height, int(lines.max()) + 1 + MARGIN_PX)),
            slice(max(0, columns.start - MARGIN_PX), min(width, columns.stop + MARGIN_PX)),
        )
        return ScaleBar(region, length)
    return None


def hide(data: npt.NDArray[Any], mask: npt.NDArray[np.bool_] | None) -> npt.NDArray[Any]:
    """Copie où la zone masquée prend la valeur médiane (modèle et alignement seulement)."""
    if mask is None or not mask.any() or mask.all():
        return data
    copy = data.copy()
    copy[mask] = np.median(data[~mask])
    return copy
