"""Extraction des métadonnées d'acquisition (au mieux : tout champ peut être absent)."""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

# Au-delà de ces bornes, la « résolution » est un réglage d'impression (72 dpi…), pas une optique.
PIXEL_UM_MIN, PIXEL_UM_MAX = 0.005, 20.0

_UNITS_UM = {
    "m": 1e6, "cm": 1e4, "mm": 1e3, "nm": 1e-3, "pm": 1e-6, "å": 1e-4,
    "um": 1.0, "µm": 1.0, "μm": 1.0, "micron": 1.0, "microns": 1.0, "micrometer": 1.0,
    "\\u00b5m": 1.0, "inch": 25400.0, "in": 25400.0,
}  # fmt: skip
_UNITS_MS = {"s": 1e3, "sec": 1e3, "ms": 1.0, "msec": 1.0, "us": 1e-3, "µs": 1e-3, "μs": 1e-3}


@dataclass
class Metadata:
    pixel_um: float | None = None
    pixel_source: str | None = None
    exposures_ms: list[float | None] = field(default_factory=list)  # une valeur par canal
    channel_names: list[str | None] = field(default_factory=list)
    objective: str | None = None
    significant_bits: int | None = None
    acquired_at: datetime | None = None
    is_transmitted: bool | None = None  # lumière blanche (True) ou fluorescence (False)
    lighting: str | None = None  # intensité d'éclairage, telle qu'écrite par le logiciel

    @property
    def magnification(self) -> float | None:
        match = re.search(r"(\d+(?:[.,]\d+)?)\s*[x×]", self.objective or "", re.IGNORECASE)
        return float(match[1].replace(",", ".")) if match else None

    def exposure(self, channel: int | None) -> float | None:
        index = channel or 0
        return self.exposures_ms[index] if index < len(self.exposures_ms) else None

    def channel_name(self, channel: int | None) -> str | None:
        index = channel or 0
        return self.channel_names[index] if index < len(self.channel_names) else None


def to_um(value: float, unit: str) -> float | None:
    factor = _UNITS_UM.get(unit.strip().lower())
    return value * factor if factor is not None else None


def to_ms(value: float, unit: str) -> float | None:
    factor = _UNITS_MS.get(unit.strip().lower())
    return value * factor if factor is not None else None


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _set_pixel(meta: Metadata, um: float | None, source: str) -> None:
    if meta.pixel_um is None and um is not None and PIXEL_UM_MIN <= um <= PIXEL_UM_MAX:
        meta.pixel_um = um
        meta.pixel_source = source


def _read_ome(xml: str, meta: Metadata) -> None:
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return

    def local(element: ET.Element) -> str:
        return element.tag.rsplit("}", 1)[-1]

    objective = next((e for e in root.iter() if local(e) == "Objective"), None)
    if objective is not None:
        magnification = _number(objective.get("NominalMagnification"))
        parts = [
            objective.get("Model"),
            f"{magnification:g}x" if magnification is not None else None,
            f"NA {objective.get('LensNA')}" if objective.get("LensNA") else None,
        ]
        meta.objective = " ".join(p for p in parts if p) or None

    pixels = next((e for e in root.iter() if local(e) == "Pixels"), None)
    if pixels is None:
        return
    size = _number(pixels.get("PhysicalSizeX"))
    if size is not None:
        _set_pixel(meta, to_um(size, pixels.get("PhysicalSizeXUnit", "µm")), "OME")
    bits = _number(pixels.get("SignificantBits"))
    meta.significant_bits = int(bits) if bits else None

    channels = [e for e in pixels if local(e) == "Channel"]
    meta.channel_names = [c.get("Name") or c.get("Fluor") for c in channels]
    exposures: list[float | None] = [None] * len(channels)
    for plane in (e for e in pixels if local(e) == "Plane"):
        index = int(plane.get("TheC", "0"))
        value = _number(plane.get("ExposureTime"))
        if value is not None and index < len(exposures) and exposures[index] is None:
            exposures[index] = to_ms(value, plane.get("ExposureTimeUnit", "s"))
    meta.exposures_ms = exposures


_EXPOSURE_RE = re.compile(
    r"exposure(?:\s*time)?\s*(?:\[?(?P<u1>ms|msec|µs|us|s|sec)\]?)?\s*[:=]\s*"
    r"(?P<v>\d+(?:[.,]\d+)?(?:e[+-]?\d+)?)\s*(?P<u2>msec|ms|µs|us|sec|s)?\b",
    re.IGNORECASE,
)


def exposure_from_text(text: str) -> float | None:
    """Cherche « Exposure: 200 ms » dans un texte libre. Sans unité, on ne devine pas."""
    match = _EXPOSURE_RE.search(text)
    if match is None:
        return None
    unit = match["u2"] or match["u1"]
    return to_ms(float(match["v"].replace(",", ".")), unit) if unit else None


def _read_evos(text: str, samples: int, meta: Metadata) -> None:
    """Microscopes EVOS : `ObjectiveLens="10x" FilterCube="GFP" ExposureUs="30000"…`."""
    tags = dict(re.findall(r'(\w+)="([^"]*)"', text))
    meta.objective = tags.get("ObjectiveLens") or None
    meta.lighting = tags.get("LightingSetting") or None
    # Une seule prise de vue, même si elle est enregistrée sur trois canaux de couleur.
    exposure = _number(tags.get("ExposureUs"))
    meta.exposures_ms = [exposure / 1000 if exposure is not None else None] * samples
    cube = tags.get("FilterCube") or None
    meta.channel_names = [cube] * samples
    meta.is_transmitted = cube.upper().startswith("TRANS") if cube else None


def extract_metadata(tif: Any) -> Metadata:
    """Lit OME-XML, ImageJ, LSM (Zeiss), STK (MetaMorph), SIS (Olympus), puis les tags TIFF."""
    meta = Metadata()
    page = tif.pages[0]

    if tif.is_ome and tif.ome_metadata:
        _read_ome(tif.ome_metadata, meta)

    date_tag = page.tags.get("DateTime")
    if date_tag is not None:
        try:
            meta.acquired_at = datetime.strptime(str(date_tag.value)[:19], "%Y:%m:%d %H:%M:%S")
        except ValueError:
            meta.acquired_at = None

    x_resolution = None
    tag = page.tags.get("XResolution")
    if tag is not None and isinstance(tag.value, tuple) and all(tag.value):
        x_resolution = tag.value[0] / tag.value[1]  # pixels par unité

    description = page.description or ""
    if "ExposureUs=" in description and "ObjectiveLens=" in description:
        _read_evos(description, int(page.samplesperpixel), meta)

    if tif.is_imagej:
        ij = tif.imagej_metadata or {}
        if x_resolution:
            _set_pixel(meta, to_um(1 / x_resolution, str(ij.get("unit", ""))), "ImageJ")
        info = ij.get("Info")
        if isinstance(info, str) and not meta.exposures_ms:
            exposure = exposure_from_text(info)
            meta.exposures_ms = [exposure] if exposure is not None else []
        labels = ij.get("Labels")
        if isinstance(labels, list | tuple) and not meta.channel_names:
            meta.channel_names = [str(label) for label in labels]

    if tif.is_lsm and tif.lsm_metadata:
        voxel = _number(tif.lsm_metadata.get("VoxelSizeX"))
        _set_pixel(meta, voxel * 1e6 if voxel else None, "LSM")

    if tif.is_stk and tif.stk_metadata:
        stk = tif.stk_metadata
        calibration = _number(stk.get("XCalibration"))
        if calibration:
            _set_pixel(meta, to_um(calibration, str(stk.get("CalibrationUnits", ""))), "MetaMorph")

    if tif.is_sis and tif.sis_metadata:
        size = _number(tif.sis_metadata.get("pixelsizex"))
        _set_pixel(meta, size * 1e6 if size else None, "Olympus SIS")
        exposure = _number(tif.sis_metadata.get("exposuretime"))
        if exposure and not meta.exposures_ms:
            meta.exposures_ms = [exposure * 1e3]

    if x_resolution and not tif.is_imagej:
        unit_tag = page.tags.get("ResolutionUnit")
        unit = {2: "inch", 3: "cm"}.get(int(unit_tag.value) if unit_tag is not None else 2)
        if unit:
            _set_pixel(meta, to_um(1 / x_resolution, unit), "tags TIFF")

    if not any(e is not None for e in meta.exposures_ms) and not tif.is_ome:
        exposure = exposure_from_text(page.description or "")
        if exposure is not None:
            meta.exposures_ms = [exposure]
    return meta
