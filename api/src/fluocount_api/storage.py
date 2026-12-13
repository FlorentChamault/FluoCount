"""Fichiers sur le volume. Les noms donnés par l'utilisateur ne servent jamais de chemin."""

from __future__ import annotations

import io
import shutil
import uuid
from pathlib import Path
from typing import Any, Literal

import numpy as np
import numpy.typing as npt
from fluocount.pipeline.load import LoadedImage, load_image
from PIL import Image

from .config import get_settings
from .models import ImageFile, Pair

Kind = Literal["gris", "fluo"]
MAX_PREVIEW_PX = 4000


def project_dir(project_id: uuid.UUID) -> Path:
    return get_settings().data_dir / str(project_id)


def file_path(file: ImageFile) -> Path:
    return project_dir(file.project_id) / "files" / f"{file.id}{Path(file.name).suffix.lower()}"


def pair_dir(pair: Pair) -> Path:
    return project_dir(pair.project_id) / str(pair.id)


def load_for_pair(file: ImageFile, kind: Kind, channel: str | None) -> LoadedImage:
    return load_image(file_path(file), kind, channel)


def save_plane(pair: Pair, kind: Kind, image: LoadedImage) -> None:
    """Copie 2D des valeurs brutes, pour l'affichage et la lecture d'un pixel sans relire le TIFF."""
    folder = pair_dir(pair)
    folder.mkdir(parents=True, exist_ok=True)
    np.save(folder / f"{kind}.npy", image.data, allow_pickle=False)


def open_plane(pair: Pair, kind: Kind) -> npt.NDArray[Any]:
    plane: npt.NDArray[Any] = np.load(pair_dir(pair) / f"{kind}.npy", mmap_mode="r", allow_pickle=False)
    return plane


def auto_contrast(plane: npt.NDArray[Any], kind: Kind) -> tuple[float, float]:
    low, high = (float(v) for v in np.percentile(plane, [0.5, 99.7] if kind == "gris" else [50, 99.7]))
    return low, high if high > low else low + 1


def render(plane: npt.NDArray[Any], low: float, high: float, kind: Kind) -> bytes:
    """Dérivé 8 bits pour l'écran. Le TIFF d'origine n'est jamais envoyé au navigateur."""
    step = max(1, -(-max(plane.shape) // MAX_PREVIEW_PX))
    view = np.asarray(plane[::step, ::step], dtype=np.float32)
    grey = (np.clip((view - low) / max(high - low, 1e-9), 0, 1) * 255).astype(np.uint8)
    if kind == "fluo":  # en vert sur noir : s'additionne à l'image en gris dans la visionneuse
        zero = np.zeros_like(grey)
        image = Image.fromarray(np.stack([zero, grey, zero], axis=2))
    else:
        image = Image.fromarray(grey)
    buffer = io.BytesIO()
    image.save(buffer, "PNG", compress_level=1)
    return buffer.getvalue()


def delete_tree(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=False) if path.exists() else None


def used_bytes(project_ids: list[uuid.UUID]) -> int:
    folders = (project_dir(p) for p in project_ids)
    return sum(f.stat().st_size for d in folders if d.exists() for f in d.rglob("*") if f.is_file())
