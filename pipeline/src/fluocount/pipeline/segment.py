"""Segmentation de toutes les cellules sur l'image en gris, puis filtrage."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np
import numpy.typing as npt

from .errors import FluoCountError

Labels = npt.NDArray[np.int32]
DEFAULT_MODEL_PATH = "/models/cpsam_v2"


@dataclass(frozen=True)
class SegmentParams:
    """Réglages par défaut choisis sur des champs publics en lumière blanche (cellules collées).

    Ceux de Cellpose (0,4 et 0) y manquaient beaucoup de cellules ; voir docs/M0.md.
    """

    diameter: float | None = None
    flow_threshold: float = 0.8
    cellprob_threshold: float = -2.0
    flatten: bool = True  # corrige l'éclairage non uniforme, sur la copie destinée au modèle


class Segmenter(Protocol):
    name: str

    def __call__(self, image: npt.NDArray[np.float32], params: SegmentParams) -> Labels: ...


class CellposeSegmenter:
    """Cellpose-SAM, chargé une seule fois. N'utilise que des poids locaux, jamais le réseau."""

    def __init__(self, model_path: str | None = None, use_gpu: bool | None = None) -> None:
        path = Path(model_path or os.environ.get("FLUOCOUNT_MODEL_PATH", DEFAULT_MODEL_PATH))
        if not path.is_file():
            # Sans ce contrôle, Cellpose téléchargerait lui-même ses poids par défaut.
            raise FluoCountError(
                f"Poids du modèle introuvables : {path}. Utilisez l'image Docker, ou indiquez "
                "leur emplacement avec la variable FLUOCOUNT_MODEL_PATH."
            )
        import torch
        from cellpose import models

        if use_gpu is None:
            use_gpu = os.environ.get("USE_GPU", "false").lower() in {"1", "true", "yes"}
        self.gpu = bool(use_gpu and torch.cuda.is_available())
        self.name = path.name
        self._batch_size = 8 if self.gpu else 1
        self._model: Any = models.CellposeModel(
            gpu=self.gpu, pretrained_model=str(path), use_bfloat16=self.gpu
        )

    def __call__(self, image: npt.NDArray[np.float32], params: SegmentParams) -> Labels:
        masks = self._model.eval(
            image,
            normalize=False,  # déjà fait par normalize_for_model
            batch_size=self._batch_size,
            diameter=params.diameter,
            flow_threshold=params.flow_threshold,
            cellprob_threshold=params.cellprob_threshold,
        )[0]
        return np.asarray(masks, dtype=np.int32).reshape(image.shape)


@dataclass
class FilterResult:
    labels: Labels
    n_border: int
    n_too_small: int
    n_too_large: int
    n_annotation: int


def filter_labels(
    labels: Labels,
    field: tuple[slice, slice],
    area_min: int | None,
    area_max: int | None,
    exclude_border: bool,
    ignored: npt.NDArray[np.bool_] | None = None,
) -> FilterResult:
    """Écarte les cellules hors gabarit ou coupées par le bord du champ commun, puis renumérote."""
    n = int(labels.max())
    areas = np.bincount(labels.ravel(), minlength=n + 1)
    inside = labels[field]
    inside_areas = np.bincount(inside.ravel(), minlength=n + 1)

    present = areas > 0
    present[0] = False
    if exclude_border:
        edge = np.zeros(n + 1, dtype=bool)
        for side in (inside[0], inside[-1], inside[:, 0], inside[:, -1]):
            edge[side] = True
        border = present & (edge | (inside_areas < areas))
    else:  # une cellule surtout hors du champ commun n'a pas d'intensité mesurable
        border = present & (inside_areas * 2 < areas)
    hidden = np.zeros(n + 1, dtype=bool)
    if ignored is not None:
        hidden[labels[ignored]] = True
        hidden &= present & ~border
    present &= ~hidden
    small = present & ~border & (areas < (area_min or 0))
    large = present & ~border & (areas > area_max) if area_max else np.zeros(n + 1, dtype=bool)

    keep = present & ~border & ~small & ~large
    renumber = np.zeros(n + 1, dtype=np.int32)
    renumber[keep] = np.arange(1, int(keep.sum()) + 1, dtype=np.int32)
    return FilterResult(
        renumber[labels], int(border.sum()), int(small.sum()), int(large.sum()), int(hidden.sum())
    )
