"""Images synthétiques : disques connus, décalage connu, fluorescence connue."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pytest
import tifffile
from scipy import ndimage
from skimage.draw import disk

from fluocount.pipeline.segment import SegmentParams

BACKGROUND = 200.0


@dataclass
class Field:
    gris: np.ndarray
    fluo: np.ndarray
    n_cells: int
    n_positive: int
    shift: tuple[int, int]


def make_field(
    size: int = 400,
    n_cells: int = 20,
    n_positive: int = 8,
    shift: tuple[int, int] = (0, 0),
    positive: float = 2000.0,
    seed: int = 1,
) -> Field:
    """Le pixel (y, x) du gris correspond au pixel (y + dy, x + dx) de la fluo."""
    rng = np.random.default_rng(seed)
    margin = 40
    centres: list[tuple[int, int]] = []
    while len(centres) < n_cells:
        y, x = (int(v) for v in rng.integers(margin, size - margin, 2))
        if all(np.hypot(y - cy, x - cx) > 42 for cy, cx in centres):
            centres.append((y, x))
    gris = np.full((size, size), 1000.0)
    fluo = np.full((size, size), BACKGROUND)
    for index, (y, x) in enumerate(centres):
        radius = int(rng.integers(12, 18))
        gris[disk((y, x), radius)] = 2500
        # Les négatives ont une faible autofluorescence, comme de vraies cellules.
        level = positive if index < n_positive else BACKGROUND * 1.2
        fluo[disk((y + shift[0], x + shift[1]), radius)] = level
    gris = ndimage.gaussian_filter(gris, 1) + rng.normal(0, 30, gris.shape)
    fluo = ndimage.gaussian_filter(fluo, 1) + rng.normal(0, 8, fluo.shape)
    return Field(gris.clip(0).astype(np.uint16), fluo.clip(0).astype(np.uint16), n_cells, n_positive, shift)


class ThresholdSegmenter:
    """Remplace Cellpose dans les tests : rapide, et suffisant pour des disques isolés."""

    name = "seuillage-test"

    def __call__(self, image: np.ndarray, params: SegmentParams) -> np.ndarray:
        labels, _ = ndimage.label(ndimage.gaussian_filter(image, 1) > 0.5)
        return labels.astype(np.int32)


@pytest.fixture
def segmenter() -> ThresholdSegmenter:
    return ThresholdSegmenter()


@pytest.fixture
def write_tiff(tmp_path: Path):  # type: ignore[no-untyped-def]
    def write(name: str, data: np.ndarray, **kwargs: object) -> Path:
        path = tmp_path / name
        tifffile.imwrite(path, data, **kwargs)
        return path

    return write
