"""Classement positive / négative à partir des intensités déjà mesurées.

Fonctions pures et rapides : changer le seuil ne demande jamais de relancer la segmentation.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

import numpy as np
import numpy.typing as npt

from .errors import Warn

Method = Literal["ratio_fond", "absolu", "otsu"]


@dataclass(frozen=True)
class ThresholdParams:
    method: Method = "ratio_fond"
    # Place le seuil dans le creux entre les cellules négatives (1,0 à 1,2 fois le fond) et les plus
    # faiblement fluorescentes, sur les champs examinés dans docs/M0.md.
    k: float = 1.4
    value: float | None = None  # pour la méthode « absolu »

    def __post_init__(self) -> None:
        if self.method == "absolu" and self.value is None:
            raise ValueError("La méthode « absolu » demande une valeur de seuil.")


@dataclass
class Classification:
    threshold: float | None
    positive: list[bool] | None  # None si aucun seuil fiable n'a pu être calculé
    warnings: list[Warn] = field(default_factory=list)


def exact_otsu(values: npt.NDArray[np.float64]) -> float:
    """Seuil d'Otsu calculé sur les valeurs elles-mêmes, au milieu de l'écart entre les deux groupes.

    La version habituelle passe par un histogramme : avec quelques dizaines de cellules, elle place
    le seuil au ras du groupe négatif et peut en faire basculer une partie.
    """
    ordered = np.sort(values)
    left = np.arange(1, ordered.size)
    right = ordered.size - left
    sums = np.cumsum(ordered)[:-1]
    between = left * right * (sums / left - (ordered.sum() - sums) / right) ** 2
    between[ordered[1:] == ordered[:-1]] = -1  # on ne coupe pas entre deux valeurs égales
    cut = int(np.argmax(between))
    return float((ordered[cut] + ordered[cut + 1]) / 2)


def classify(means: Sequence[float], background: float, params: ThresholdParams) -> Classification:
    """Une cellule est positive si l'intensité de son cœur dépasse strictement le seuil."""
    warnings: list[Warn] = []
    if params.method == "absolu":
        assert params.value is not None
        threshold = float(params.value)
    elif params.method == "ratio_fond":
        if background <= 0:
            return Classification(None, None, [Warn(
                "fond_nul",
                "Le fond de l'image fluo vaut 0 : la méthode « ratio du fond » ne peut pas "
                "fonctionner et aucun pourcentage n'est calculé. Choisissez un seuil absolu.",
            )])  # fmt: skip
        threshold = background * params.k
    else:
        values = np.asarray(means, dtype=np.float64)
        if values.size < 2 or values.min() == values.max():
            return Classification(None, None, [Warn(
                "otsu_impossible",
                "La méthode Otsu demande au moins deux cellules d'intensités différentes : "
                "aucun pourcentage n'est calculé.",
            )])  # fmt: skip
        threshold = exact_otsu(values)
        low, high = values[values <= threshold], values[values > threshold]
        # Otsu coupe toujours en deux, même un témoin où aucune cellule n'est positive.
        if high.mean() - background < 2 * max(low.mean() - background, 1e-9):
            warnings.append(Warn(
                "otsu_peu_separe",
                "Otsu sépare toujours les cellules en deux groupes, or ici leurs intensités sont "
                "proches : le pourcentage est sans doute faux (champ témoin ?).",
            ))  # fmt: skip
    return Classification(threshold, [bool(m > threshold) for m in means], warnings)
