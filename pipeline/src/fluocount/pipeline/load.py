"""Lecture des images : structure, canaux, plans Z, profondeur réelle.

Règle absolue : les valeurs brutes ne sont jamais modifiées. Ce module ne fait que choisir des
pixels (canal, plan, projection maximale) ; il ne convertit ni ne remet jamais à l'échelle la fluo.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import tifffile
from PIL import Image
from scipy import ndimage

from .annotations import ScaleBar, find_scale_bar
from .errors import FluoCountError, Warn
from .metadata import Metadata, extract_metadata
from .qc import sharpness

# Les avertissements internes de tifffile ne concernent pas l'utilisatrice ; les cas utiles
# (fichiers OME incomplets…) sont détectés et signalés explicitement ci-dessous.
logging.getLogger("tifffile").setLevel(logging.CRITICAL)

Array = npt.NDArray[Any]

TIFF_SUFFIXES = {".tif", ".tiff", ".lsm", ".stk"}
COMPRESSED_SUFFIXES = {".jpg", ".jpeg", ".png"}
VENDOR_SUFFIXES = {
    ".czi": "Zeiss", ".nd2": "Nikon", ".lif": "Leica", ".lof": "Leica",
    ".oib": "Olympus", ".oif": "Olympus", ".vsi": "Olympus",
}  # fmt: skip

MAX_SIDE_PX = 30_000
MAX_CHANNELS_GUESS = 4  # un axe sans nom et court est pris pour des canaux, sinon pour des plans
RGB_NAMES = {"r": 0, "g": 1, "b": 2}


@dataclass(frozen=True)
class Depth:
    """Profondeur réelle. `max_value` est la valeur d'un pixel saturé (None si inconnue)."""

    container_bits: int
    bits: int | None
    max_value: float | None
    source: str  # "métadonnées", "estimée" ou "inconnue"


@dataclass
class ImageInfo:
    path: Path
    format: str
    axes: str
    shape: tuple[int, ...]
    dtype: str
    height: int
    width: int
    is_rgb: bool
    n_channels: int
    channel_axis: str | None  # lettre de l'axe des canaux ; None si un seul canal
    channel_axis_is_guess: bool
    n_z: int
    n_t: int
    depth: Depth
    metadata: Metadata
    scale_bar: ScaleBar | None = None
    warnings: list[Warn] = field(default_factory=list)


@dataclass
class LoadedImage:
    """Image 2D prête à mesurer. `data` a le type d'origine (sauf luminance d'un gris RGB)."""

    data: Array
    info: ImageInfo
    channel: int | None
    z: str | None  # ex. "max" ou "plan 3"
    depth: Depth
    warnings: list[Warn] = field(default_factory=list)

    @property
    def ignored(self) -> npt.NDArray[np.bool_] | None:
        """Pixels incrustés par le logiciel (barre d'échelle), à ne jamais mesurer."""
        bar = self.info.scale_bar
        return bar.mask((self.info.height, self.info.width)) if bar else None


def detect_depth(data: Array, significant_bits: int | None = None) -> Depth:
    """Déduit la profondeur réelle, p. ex. 12 bits rangés dans un fichier 16 bits."""
    container = data.dtype.itemsize * 8
    if data.dtype.kind not in "ui":
        return Depth(container, None, None, "inconnue")
    if container == 8:
        return Depth(8, 8, 255.0, "métadonnées")
    if container > 16 or data.dtype.kind == "i":
        # 32 bits ou entiers signés : le plafond du capteur n'est pas déductible.
        return Depth(container, None, None, "inconnue")

    peak = int(data.max())
    # Certaines caméras 12/14 bits décalent leurs valeurs vers le haut (multiples de 16 ou de 4).
    step = int(np.gcd.reduce(data.ravel())) if peak else 0
    shifted = next((b for b, s in ((12, 16), (14, 4)) if step == s and peak > (1 << b) - 1), None)
    if shifted:
        return Depth(16, shifted, float(((1 << shifted) - 1) << (16 - shifted)), "estimée")
    if significant_bits and 8 < significant_bits < 16 and peak < 1 << significant_bits:
        return Depth(16, significant_bits, float((1 << significant_bits) - 1), "métadonnées")
    bits = next(b for b in (12, 14, 16) if peak < 1 << b)
    return Depth(16, bits, float((1 << bits) - 1), "estimée")


def _check_path(path: Path) -> str:
    if not path.is_file():
        raise FluoCountError(f"Fichier introuvable : {path}")
    suffix = path.suffix.lower()
    if suffix in VENDOR_SUFFIXES:
        raise FluoCountError(
            f"« {path.name} » est un fichier {VENDOR_SUFFIXES[suffix]} ({suffix}), pas un TIFF. "
            "Exportez-le en TIFF ou OME-TIFF depuis le logiciel du microscope, sans compression "
            "ni conversion en 8 bits."
        )
    if suffix not in TIFF_SUFFIXES | COMPRESSED_SUFFIXES:
        raise FluoCountError(f"Format non accepté : « {path.name} ». Formats acceptés : TIFF, PNG, JPEG.")
    return suffix


def _check_size(path: Path, height: int, width: int) -> None:
    if height > MAX_SIDE_PX or width > MAX_SIDE_PX:
        raise FluoCountError(f"« {path.name} » est trop grande : {width} × {height} px.")


def _read_tiff(path: Path) -> tuple[Array, str, str, Metadata, list[Warn]]:
    warnings: list[Warn] = []
    try:
        # _multifile=False : un OME-TIFF ne doit pas aller lire les fichiers voisins.
        with tifffile.TiffFile(path, _multifile=False) as tif:
            meta = extract_metadata(tif)
            kind = next(
                (n for n, f in (
                    ("OME-TIFF", tif.is_ome), ("TIFF ImageJ/Fiji", tif.is_imagej),
                    ("LSM Zeiss", tif.is_lsm), ("STK MetaMorph", tif.is_stk),
                    ("TIFF Olympus SIS", tif.is_sis),
                ) if f),
                "TIFF",
            )  # fmt: skip
            series_list = tif.series
            series = series_list[0]
            data = None
            incomplete = any(page is None for page in series.pages)
            if incomplete:  # tifffile remplirait les plans absents de zéros
                with tifffile.TiffFile(path, is_ome=False) as alone:
                    series_list = alone.series
                    series = series_list[0]
                    data = series.asarray()
            if incomplete or (tif.is_ome and series.kind != "ome"):
                # Les métadonnées décrivent tout le lot : impossible de savoir quel canal est ici.
                if len(meta.channel_names) > 1:
                    meta.channel_names, meta.exposures_ms = [], []
                warnings.append(
                    Warn(
                        "ome_incomplet",
                        "Ce fichier fait partie d'un ensemble OME-TIFF : seules les images qu'il "
                        "contient réellement sont utilisées.",
                    )
                )
            height_axis = series.axes.index("Y")
            width_axis = series.axes.index("X")
            _check_size(path, series.shape[height_axis], series.shape[width_axis])
            if len(series_list) > 1:
                warnings.append(Warn(
                    "plusieurs_series",
                    f"Le fichier contient {len(series_list)} images indépendantes : "
                    "seule la première est utilisée.",
                ))  # fmt: skip
            photometric = getattr(tif.pages[0].photometric, "name", "")
            if photometric == "MINISWHITE":
                warnings.append(Warn(
                    "contraste_inverse",
                    "Ce TIFF est enregistré en contraste inversé (blanc = 0) : une cellule "
                    "brillante à l'écran peut y avoir une valeur faible. Réexportez-le en "
                    "niveaux de gris standard avant de mesurer la fluorescence.",
                ))  # fmt: skip
            elif photometric == "PALETTE" and tif.pages[0].dtype == np.uint8:
                warnings.append(Warn(
                    "palette",
                    "Ce TIFF utilise une palette de couleurs : les mesures portent sur les "
                    "valeurs enregistrées, pas sur les couleurs affichées.",
                ))  # fmt: skip
            if data is None:
                data = series.asarray()
            return data, series.axes, kind, meta, warnings
    except FluoCountError:
        raise
    except Exception as exc:
        raise FluoCountError(f"Impossible de lire le TIFF « {path.name} » ({exc}).") from exc


def _read_compressed(path: Path) -> tuple[Array, str, str, Metadata, list[Warn]]:
    try:
        with Image.open(path) as opened:
            image: Image.Image = opened
            if opened.format not in {"PNG", "JPEG"}:
                raise FluoCountError(f"« {path.name} » n'est pas une image PNG ou JPEG valide.")
            _check_size(path, image.height, image.width)
            kind = opened.format
            if image.mode in {"P", "RGBA", "CMYK", "YCbCr"}:
                image = image.convert("RGB")
            elif image.mode == "LA":
                image = image.convert("L")
            data = np.asarray(image)
            if image.mode.startswith("I"):
                data = data.astype(np.uint16)  # PNG 16 bits, que Pillow peut élargir à 32 bits
    except FluoCountError:
        raise
    except Exception as exc:
        raise FluoCountError(f"Impossible de lire l'image « {path.name} » ({exc}).") from exc
    warning = Warn("format_compresse", "Format compressé (PNG/JPEG) : mesures d'intensité moins fiables.")
    return data, "YXS" if data.ndim == 3 else "YX", kind, Metadata(), [warning]


def _organise(data: Array, axes: str, name: str) -> tuple[Array, str | None, bool, bool]:
    """Réordonne en (T, C, Z, Y, X). Retourne aussi l'axe des canaux, est-il deviné, est-ce RGB."""
    sizes = dict(zip(axes, data.shape, strict=True))
    is_rgb = sizes.get("S", 1) >= 3
    if sizes.get("S", 1) == 2:
        raise FluoCountError(f"Structure TIFF non prise en charge : {name} (axes {axes}).")
    unknown = [a for a in axes if a not in "TCZYXS" and sizes[a] > 1]
    if len(unknown) > 1:
        raise FluoCountError(
            f"Structure TIFF non prise en charge : « {name} » a les axes {axes} {data.shape}."
        )

    channel_axis = "S" if is_rgb else ("C" if sizes.get("C", 1) > 1 else None)
    if is_rgb and sizes.get("C", 1) > 1:
        raise FluoCountError(f"« {name} » mélange canaux et couleurs RGB : réexportez-le en TIFF.")
    z_axis = "Z"
    guessed = False
    if unknown:
        axis = unknown[0]
        if channel_axis is None and sizes[axis] <= MAX_CHANNELS_GUESS:
            channel_axis, guessed = axis, True
        elif sizes.get("Z", 1) == 1:
            z_axis = axis
        else:
            raise FluoCountError(f"Structure TIFF non prise en charge : « {name} » (axes {axes}).")

    order = ["T", channel_axis or "C", z_axis, "Y", "X"]
    # Axes de longueur 1 hors de l'ordre voulu : on les retire ; axes absents : on les ajoute.
    for position in range(len(axes) - 1, -1, -1):
        if axes[position] not in order:
            data = np.take(data, 0, axis=position)
            axes = axes[:position] + axes[position + 1 :]
    for axis in order:
        if axis not in axes:
            data, axes = data[np.newaxis], axis + axes
    data = np.transpose(data, [axes.index(a) for a in order])
    if is_rgb:
        data = data[:, :3]  # sans la transparence éventuelle
    return data, channel_axis, guessed, is_rgb


def _open(path: Path) -> tuple[Array, ImageInfo]:
    suffix = _check_path(path)
    reader = _read_compressed if suffix in COMPRESSED_SUFFIXES else _read_tiff
    raw, axes, kind, meta, warnings = reader(path)
    if raw.dtype.kind not in "uif":
        raise FluoCountError(f"Type de pixel non pris en charge dans « {path.name} » : {raw.dtype}.")
    if raw.size == 0:
        raise FluoCountError(f"« {path.name} » est vide.")
    stack, channel_axis, guessed, is_rgb = _organise(raw, axes, path.name)
    n_t, n_c, n_z, height, width = stack.shape
    if n_t > 1:
        warnings.append(Warn("serie_temporelle", f"{n_t} temps dans le fichier : le premier est utilisé."))
    info = ImageInfo(
        path=path, format=kind, axes=axes, shape=tuple(raw.shape), dtype=str(raw.dtype),
        height=height, width=width, is_rgb=is_rgb, n_channels=n_c, channel_axis=channel_axis,
        channel_axis_is_guess=guessed, n_z=n_z, n_t=n_t,
        depth=detect_depth(stack, meta.significant_bits), metadata=meta,
        scale_bar=find_scale_bar(stack[0, :, 0]),
        warnings=warnings,
    )  # fmt: skip
    return stack, info


def inspect_file(path: Path) -> tuple[ImageInfo, Array]:
    """Structure du fichier et pixels réordonnés (T, C, Z, Y, X), valeurs brutes."""
    stack, info = _open(path)
    return info, stack


def dominant_channel(channels: Array) -> int:
    """Canal RGB qui porte le signal : celui dont la couleur ressort le plus du fond."""
    # On retire la part commune aux trois canaux : une barre d'échelle blanche n'a pas de couleur.
    colour = channels.astype(np.int32) - channels.min(axis=0).astype(np.int32)
    spans = [float(np.percentile(c, 99.9)) - float(np.median(c)) for c in colour]
    if max(spans) <= 0:
        spans = [float(c.max()) - float(c.min()) for c in colour]
    return int(np.argmax(spans))


def _parse_channel(channel: str | None) -> int | str | None:
    if channel is None or channel == "auto":
        return channel
    text = channel.lower()
    if text in RGB_NAMES:
        return text
    if text.isdigit():
        return int(text)
    raise FluoCountError(f"Canal inconnu : « {channel} ». Valeurs possibles : auto, r, g, b ou 0, 1, 2…")


def load_image(path: Path, role: str, channel: str | None = None, z: int | None = None) -> LoadedImage:
    """Charge une image 2D. `role` vaut « gris » ou « fluo » et décide du traitement des Z et du RGB."""
    stack, info = _open(path)
    wanted = _parse_channel(channel)
    warnings = list(info.warnings)
    planes = stack[0]  # (C, Z, Y, X)

    if isinstance(wanted, int) and info.n_channels == 1 and wanted < planes.shape[1]:
        # Fiji enregistre souvent deux canaux comme une « pile Z » : on respecte le choix explicite.
        if planes.shape[1] > 1:
            planes = planes.transpose(1, 0, 2, 3)
    elif isinstance(wanted, int) and wanted >= planes.shape[0]:
        raise FluoCountError(
            f"« {path.name} » n'a pas de canal {wanted} (canaux disponibles : 0 à {planes.shape[0] - 1})."
        )
    if isinstance(wanted, str) and wanted in RGB_NAMES and not info.is_rgb:
        raise FluoCountError(f"« {path.name} » n'est pas en couleurs : le canal « {wanted} » n'existe pas.")

    index: int | None
    if isinstance(wanted, int):
        index = wanted
    elif planes.shape[0] == 1:
        index = None
    elif isinstance(wanted, str) and wanted in RGB_NAMES:
        index = RGB_NAMES[wanted]
    elif info.is_rgb:
        index = dominant_channel(planes) if role == "fluo" else None
    else:
        names = [f"{i} = {n}" for i, n in enumerate(info.metadata.channel_names) if n]
        detail = f" ({', '.join(names)})" if names else ""
        raise FluoCountError(
            f"« {path.name} » contient {planes.shape[0]} canaux{detail} : "
            f"précisez lequel est l'image {role} (--canal-{role})."
        )

    if index is None and info.is_rgb:  # gris enregistré en couleurs : luminance
        r, g, b = (planes[i].astype(np.float32) for i in range(3))
        volume = 0.2126 * r + 0.7152 * g + 0.0722 * b
    else:
        volume = planes[index or 0]

    data, z_used = _pick_plane(volume, role, z, path.name)
    data = np.ascontiguousarray(data)
    if data.dtype.kind == "f" and not np.isfinite(data).all():
        raise FluoCountError(f"« {path.name} » contient des pixels sans valeur (NaN ou infini).")
    if info.scale_bar:
        warnings.append(
            Warn(
                "echelle_incrustee",
                "Une barre d'échelle est incrustée dans l'image : cette zone est ignorée et les cellules "
                "qu'elle touche ne sont pas comptées. Désactivez-la à l'enregistrement.",
            )
        )
    if role == "fluo" and data.dtype == np.uint8:
        warnings.append(
            Warn(
                "fluo_8_bits",
                "Image fluo en 8 bits (256 niveaux seulement) : les cellules faiblement fluorescentes "
                "sont mal distinguées du fond. Enregistrez en TIFF 16 bits monochrome si possible.",
            )
        )
    depth = detect_depth(data, info.metadata.significant_bits)
    if info.depth.bits and depth.bits and depth.source == "estimée":
        depth = info.depth  # le fichier entier renseigne mieux qu'un seul plan
    return LoadedImage(data, info, index, z_used, depth, warnings)


def _pick_plane(volume: Array, role: str, z: int | None, name: str) -> tuple[Array, str | None]:
    n_z = volume.shape[0]
    if z is not None:
        if not 0 <= z < n_z:
            raise FluoCountError(f"« {name} » n'a pas de plan Z {z} (plans disponibles : 0 à {n_z - 1}).")
        return volume[z], f"plan {z}" if n_z > 1 else None
    if n_z == 1:
        return volume[0], None
    if role == "fluo":
        return volume.max(axis=0), "projection maximale"
    best = max(range(n_z), key=lambda i: sharpness(volume[i]))
    return volume[best], f"plan {best} (le plus net)"


def normalize_for_model(data: Array, low: float = 1.0, high: float = 99.8) -> npt.NDArray[np.float32]:
    """Copie normalisée par percentiles dans [0, 1], uniquement pour le modèle et l'affichage."""
    lo, hi = (float(v) for v in np.percentile(data, [low, high]))
    if not math.isfinite(hi - lo) or hi <= lo:
        return np.zeros(data.shape, dtype=np.float32)
    scaled = (data.astype(np.float32) - lo) / (hi - lo)
    return np.asarray(np.clip(scaled, 0.0, 1.0), dtype=np.float32)


def flatten_illumination(data: Array, diameter: float | None) -> npt.NDArray[np.float32]:
    """Copie à l'éclairage uniformisé, pour le modèle seulement : jamais pour mesurer."""
    sigma = 0.75 * diameter if diameter else max(data.shape) / 14
    image = data.astype(np.float32)
    image = image - min(float(image.min()), 0.0)
    blurred = ndimage.gaussian_filter(image, sigma)
    return np.asarray(image / np.maximum(blurred, 1e-3 * max(float(image.max()), 1e-6)), dtype=np.float32)
