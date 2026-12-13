"""Contrôle de bout en bout avec le vrai modèle, à lancer dans l'image Docker sans réseau."""

import sys
import tempfile
from pathlib import Path

import numpy as np
import tifffile
from scipy import ndimage
from skimage.draw import disk

from fluocount.pipeline.load import load_image
from fluocount.pipeline.run import analyze_pair
from fluocount.pipeline.segment import CellposeSegmenter

rng = np.random.default_rng(0)
gris, fluo = np.full((256, 256), 1000.0), np.full((256, 256), 200.0)
for index, (y, x) in enumerate((y, x) for y in (50, 128, 206) for x in (50, 128, 206)):
    gris[disk((y, x), 15)] = 2500
    fluo[disk((y, x), 15)] = 2000 if index < 4 else 240
folder = Path(tempfile.mkdtemp())
for name, image, noise in (("gris", gris, 30), ("fluo", fluo, 8)):
    noisy = ndimage.gaussian_filter(image, 1) + rng.normal(0, noise, image.shape)
    tifffile.imwrite(folder / f"{name}.tif", noisy.astype(np.uint16))

result = analyze_pair(
    load_image(folder / "gris.tif", "gris"), load_image(folder / "fluo.tif", "fluo"), CellposeSegmenter()
)
print(f"total={result.total} positives={result.positives}")
sys.exit(0 if (result.total, result.positives) == (9, 4) else 1)
