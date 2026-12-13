"""Contrôle qualité : netteté et saturation."""

from __future__ import annotations

from typing import Any

import numpy as np
import numpy.typing as npt
from scipy import ndimage

SATURATION_WARN_FRACTION = 0.01
TEXTURE_RATIO = 2.0


def sharpness(data: npt.NDArray[Any]) -> float:
    """Variance du laplacien, rapportée au contraste de l'image.

    Sans cette division, le score dépendrait du temps de pose : une image sombre mais nette
    paraîtrait floue. Un léger lissage évite de prendre le bruit du capteur pour du détail.
    """
    smooth = ndimage.gaussian_filter(data.astype(np.float32), 1.0)
    low, high = np.percentile(smooth, [1, 99])
    contrast = float(high - low)
    if contrast <= 0:
        return 0.0
    return float(np.var(ndimage.laplace(smooth / contrast)))


def saturated_fraction(data: npt.NDArray[Any], max_value: float | None) -> float | None:
    """Part des pixels au plafond du capteur (None si ce plafond est inconnu)."""
    if max_value is None:
        return None
    return float(np.mean(data >= max_value))


def texture_outside_cells(
    flat: npt.NDArray[np.float32],
    labels: npt.NDArray[np.int32],
    ignored: npt.NDArray[np.bool_],
    margin_px: int = 12,  # deux fois le lissage de la texture
) -> float:
    """Part des zones du gris qui ont une texture de cellule mais aucune cellule détectée.

    Repère les amas oubliés, même non fluorescents : ce sont eux qui gonflent le pourcentage sans
    laisser de trace dans la fluo. `flat` est l'image à l'éclairage uniformisé.
    """
    visible = ~ignored
    detail = flat - ndimage.gaussian_filter(flat, 3.0)
    noise = 1.4826 * float(np.median(np.abs(detail[visible]))) if visible.any() else 0.0
    if noise <= 0:
        return 0.0
    # Sans ce plafond, un débris très contrasté ferait passer tout son voisinage pour texturé.
    detail = np.clip(detail, -5 * noise, 5 * noise)
    texture = np.sqrt(ndimage.gaussian_filter(detail**2, 6.0))
    # Le fond vide est la partie la plus lisse ; une cellule est nettement plus texturée que lui.
    values = texture[visible]
    empty = float(np.median(values[values <= np.percentile(values, 40)]))
    textured = visible & (texture > TEXTURE_RATIO * empty)
    total = int(textured.sum())
    if total < 0.005 * textured.size:
        return 0.0
    if not labels.any():
        return 1.0
    far = textured & (ndimage.distance_transform_edt(labels == 0) > margin_px)
    # Une zone bien plus petite qu'une cellule est une poussière, pas un oubli.
    areas = np.bincount(labels.ravel())[1:]
    zones, _ = ndimage.label(far)
    zone_areas = np.bincount(zones.ravel())
    zone_areas[0] = 0
    missed = zone_areas[zone_areas >= 0.5 * np.median(areas[areas > 0])].sum()
    return float(missed / total)
