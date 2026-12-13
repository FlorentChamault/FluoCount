"""Image de contrôle : gris + fluo en vert + contours."""

from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw
from skimage.segmentation import find_boundaries

from .annotations import hide
from .load import LoadedImage, normalize_for_model
from .register import common_field
from .run import PairResult

COLORS = {"pos": (60, 255, 60), "neg": (255, 60, 60), None: (255, 210, 0)}
EXCLUDED = (150, 150, 150)


def render_overlay(
    gris: LoadedImage, fluo: LoadedImage, result: PairResult, fluo_opacity: float = 0.6
) -> Image.Image:
    base = normalize_for_model(hide(gris.data, gris.ignored)) * 200
    rgb = np.repeat(base[..., np.newaxis], 3, axis=2)

    # Le contraste part du fond et monte au moins jusqu'à deux fois le seuil : un témoin négatif
    # reste sombre, au lieu d'avoir son bruit étiré jusqu'au vert vif.
    low = result.background
    clean_fluo = hide(fluo.data, fluo.ignored)
    high = max(float(np.percentile(clean_fluo, 99.8)), 2 * (result.threshold or 0), low + 1)
    gris_field, fluo_field = common_field(gris.data.shape, result.registration.dy, result.registration.dx)
    signal = np.clip((clean_fluo[fluo_field].astype(np.float32) - low) / (high - low), 0, 1)
    alpha = fluo_opacity * signal
    for index, color in enumerate((0.0, 190.0, 0.0)):
        plane = rgb[..., index]
        plane[gris_field] = plane[gris_field] * (1 - alpha) + color * alpha

    removed = np.where(result.labels > 0, 0, result.all_labels)
    rgb[find_boundaries(removed, mode="thick")] = EXCLUDED

    image = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8))
    draw = ImageDraw.Draw(image)
    width = max(1, round(max(image.size) / 500))
    # Les positives en dernier : leur contour ne doit pas être recouvert par celui d'une voisine.
    for cell in sorted(result.cells, key=lambda c: c.auto_state == "pos"):
        points = [(x, y) for x, y in cell.contour]
        # Liseré sombre : un contour vert resterait invisible sur une cellule verte.
        draw.line(points, fill=(0, 0, 0), width=width + 2, joint="curve")
        draw.line(points, fill=COLORS[cell.auto_state], width=width, joint="curve")
    return image
