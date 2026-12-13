"""Analyse complète d'une paire : recalage → segmentation → mesures → classement → contrôles."""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np
import numpy.typing as npt

from .annotations import hide
from .classify import ThresholdParams, classify
from .errors import FluoCountError, Warn
from .load import LoadedImage, flatten_illumination, normalize_for_model
from .measure import Cell, background, green_spots, measure_cells, signal_outside_cells
from .qc import SATURATION_WARN_FRACTION, saturated_fraction, sharpness, texture_outside_cells
from .register import Registration, common_field, register
from .segment import Labels, Segmenter, SegmentParams, filter_labels

FEW_CELLS = 5
DEBRIS_AREA_FRACTION = 0.03  # une petite cellule ronde doit passer
MAX_SIGNAL_OUTSIDE = 0.3
MAX_TEXTURE_OUTSIDE = 0.07


@dataclass(frozen=True)
class AnalysisParams:
    segment: SegmentParams = field(default_factory=SegmentParams)
    threshold: ThresholdParams = field(default_factory=ThresholdParams)
    area_min: int | None = None  # None = 3 % de l'aire attendue si le diamètre est donné ; 0 = aucun
    area_max: int | None = None
    exclude_border: bool = True
    max_shift_px: int = 50
    shift: tuple[int, int] | None = None  # (dy, dx) imposé ; None = automatique
    pixel_um: float | None = None  # prioritaire sur les métadonnées
    # Ne signalent qu'un flou marqué (environ 4 px). Étalonnés sur 22 champs publics en 40x :
    # à revoir avec les images du microscope utilisé.
    sharpness_min_gris: float = 2e-5
    sharpness_min_fluo: float = 2e-6

    @property
    def effective_area_min(self) -> int:
        """Aire sous laquelle un objet est pris pour une poussière ou un débris."""
        if self.area_min is not None:
            return self.area_min
        if self.segment.diameter is None:
            return 0
        return round(DEBRIS_AREA_FRACTION * math.pi * (self.segment.diameter / 2) ** 2)


@dataclass
class PairResult:
    cells: list[Cell]
    labels: Labels  # cellules retenues
    all_labels: Labels  # avec les cellules écartées
    background: float
    threshold: float | None
    registration: Registration
    excluded: dict[str, int]
    green_spots: list[list[list[float]]]  # taches vertes hors des cellules, à examiner
    pixel_um: float | None
    sharpness_gris: float
    sharpness_fluo: float
    saturation: float | None
    texture_outside: float
    warnings: list[Warn]
    timings_s: dict[str, float]
    model: str

    @property
    def total(self) -> int:
        return len(self.cells)

    @property
    def positives(self) -> int | None:
        if self.threshold is None:
            return None
        return sum(c.auto_state == "pos" for c in self.cells)

    @property
    def pct_positives(self) -> float | None:
        positives = self.positives
        return 100 * positives / self.total if positives is not None and self.total else None


def _register(gris: LoadedImage, fluo: LoadedImage, params: AnalysisParams) -> Registration:
    if params.shift is None:
        # La barre d'échelle est au même endroit dans les deux images : elle fausserait l'alignement.
        return register(hide(gris.data, gris.ignored), hide(fluo.data, fluo.ignored), params.max_shift_px)
    dy, dx = params.shift
    if abs(dy) >= gris.data.shape[0] or abs(dx) >= gris.data.shape[1]:
        raise FluoCountError("Le décalage imposé est plus grand que l'image.")
    return Registration(dy, dx, "manuel")


def check_pair(gris: LoadedImage, fluo: LoadedImage) -> None:
    """Refuse tout de suite deux images qui ne peuvent pas montrer le même champ."""
    if gris.info.metadata.is_transmitted is False and fluo.info.metadata.is_transmitted is True:
        raise FluoCountError(
            f"Les deux images semblent inversées : d'après le microscope, « {gris.info.path.name} » est la "
            f"fluo et « {fluo.info.path.name} » l'image en gris. Échangez-les."
        )
    for image, expected in ((gris, True), (fluo, False)):
        if image.info.metadata.is_transmitted is (not expected):
            kind = "en gris" if expected else "fluo"
            raise FluoCountError(
                f"D'après le microscope, « {image.info.path.name} » n'est pas une image {kind}."
            )
    a, b = gris.info.metadata.magnification, fluo.info.metadata.magnification
    if a and b and a != b:
        raise FluoCountError(
            f"Les deux images n'ont pas été prises avec le même objectif (gris : {a:g}x, fluo : {b:g}x). "
            "Elles ne montrent donc pas le même champ : aucun pourcentage ne peut être calculé."
        )
    if gris.data.shape != fluo.data.shape:
        (gh, gw), (fh, fw) = gris.data.shape, fluo.data.shape
        raise FluoCountError(
            f"Les deux images n'ont pas la même taille (gris : {gw} × {gh} px, fluo : {fw} × {fh} px). "
            "Elles doivent venir du même champ, avec le même objectif et le même binning."
        )


def _ignored(
    gris: LoadedImage, fluo: LoadedImage, gris_field: tuple[slice, slice], fluo_field: tuple[slice, slice]
) -> npt.NDArray[np.bool_]:
    """Pixels incrustés dans l'une ou l'autre image, dans le repère du gris."""
    ignored = np.zeros(gris.data.shape, dtype=bool)
    if gris.ignored is not None:
        ignored |= gris.ignored
    if fluo.ignored is not None:
        ignored[gris_field] |= fluo.ignored[fluo_field]
    return ignored


def analyze_pair(
    gris: LoadedImage,
    fluo: LoadedImage,
    segmenter: Segmenter,
    params: AnalysisParams | None = None,
    progress: Callable[[str], None] = lambda step: None,
) -> PairResult:
    params = params or AnalysisParams()
    check_pair(gris, fluo)
    warnings = list(dict.fromkeys(gris.warnings + fluo.warnings))
    timings: dict[str, float] = {}
    clock = time.perf_counter()

    def lap(name: str) -> None:
        nonlocal clock
        now = time.perf_counter()
        timings[name] = round(now - clock, 2)
        clock = now

    progress("Alignement des deux images")
    registration = _register(gris, fluo, params)
    warnings += registration.warnings
    gris_field, fluo_field = common_field(gris.data.shape, registration.dy, registration.dx)
    ignored = _ignored(gris, fluo, gris_field, fluo_field)
    lap("recalage")

    progress("Détection des cellules (étape la plus longue)")
    model_input = hide(gris.data, gris.ignored)
    if params.segment.flatten:
        model_input = flatten_illumination(model_input, params.segment.diameter)
    all_labels = segmenter(normalize_for_model(model_input), params.segment)
    lap("segmentation")

    progress("Mesure de la fluorescence")
    filtered = filter_labels(
        all_labels, gris_field, params.effective_area_min, params.area_max, params.exclude_border, ignored
    )
    # Le fond se calcule hors de *toutes* les cellules, y compris celles qui sont écartées.
    fond, reliable = background(fluo.data[fluo_field], all_labels[gris_field], ignored[gris_field])
    if not reliable:
        warnings.append(Warn(
            "fond_incertain",
            "Les cellules couvrent presque toute l'image : le fond fluo est estimé de façon "
            "approximative. Préférez un seuil absolu, mesuré sur un témoin négatif.",
        ))  # fmt: skip
    pixel_um = params.pixel_um or gris.info.metadata.pixel_um or fluo.info.metadata.pixel_um
    cells = measure_cells(filtered.labels, fluo.data, gris_field, fluo_field, fond, pixel_um)
    result = classify([c.core_fluo for c in cells], fond, params.threshold)
    if cells or result.threshold is not None:
        warnings += result.warnings
    if result.positive is not None:
        for cell, positive in zip(cells, result.positive, strict=True):
            cell.auto_state = "pos" if positive else "neg"
    lap("mesures")

    clean_fluo = hide(fluo.data, fluo.ignored)
    spots = green_spots(
        clean_fluo[fluo_field], all_labels[gris_field], fond, gris_field[0].start, gris_field[1].start
    )
    saturation = saturated_fraction(clean_fluo, fluo.depth.max_value)
    score_gris, score_fluo = sharpness(hide(gris.data, gris.ignored)), sharpness(clean_fluo)
    if score_gris < params.sharpness_min_gris:
        warnings.append(Warn("gris_flou", "L'image en gris semble floue : le comptage peut être faux."))
    # Sans cellule positive, la fluo n'a pas de détail : la juger floue n'aurait pas de sens.
    if any(c.auto_state == "pos" for c in cells) and score_fluo < params.sharpness_min_fluo:
        warnings.append(Warn("fluo_floue", "L'image fluo semble floue."))
    if saturation is not None and saturation > SATURATION_WARN_FRACTION:
        warnings.append(Warn(
            "fluo_saturee",
            f"{saturation:.1%} des pixels fluo sont saturés : le pourcentage reste utilisable, "
            "mais pas les intensités. Réduisez le temps de pose.",
        ))  # fmt: skip
    texture_outside = texture_outside_cells(
        flatten_illumination(hide(gris.data, gris.ignored), params.segment.diameter), all_labels, ignored
    )
    if texture_outside > MAX_TEXTURE_OUTSIDE:
        warnings.append(
            Warn(
                "cellules_manquees",
                f"Des cellules semblent oubliées sur l'image en gris ({texture_outside:.0%} des zones "
                "texturées ne sont pas détourées). Si elles ne sont pas fluorescentes, le pourcentage "
                "affiché est trop élevé. Essayez un autre --diametre.",
            )
        )
    if len(cells) < FEW_CELLS:
        warnings.append(Warn(
            "peu_de_cellules",
            f"Seulement {len(cells)} cellule(s) retenue(s) : le pourcentage n'est pas représentatif.",
        ))  # fmt: skip
    if result.threshold is not None and cells:
        areas = sorted(c.area_px for c in cells)
        missed, outside = signal_outside_cells(
            clean_fluo[fluo_field], all_labels[gris_field], result.threshold, areas[len(areas) // 2] / 4
        )
        if missed or outside > MAX_SIGNAL_OUTSIDE:
            zones = f", dont {missed} zone(s) isolée(s)" if missed else ""
            warnings.append(
                Warn(
                    "fluo_hors_cellules",
                    f"{outside:.0%} de la surface fluorescente est hors des cellules détectées{zones} : "
                    "cellules manquées sur l'image en gris, mauvaise paire ou décalage. Le pourcentage "
                    "est à vérifier sur l'image superposée.",
                )
            )
    lap("controles")

    excluded = {
        "bord": filtered.n_border,
        "trop_petites": filtered.n_too_small,
        "trop_grandes": filtered.n_too_large,
        "sous_echelle": filtered.n_annotation,
    }
    return PairResult(
        cells=cells, labels=filtered.labels, all_labels=all_labels, background=fond,
        threshold=result.threshold, registration=registration, excluded=excluded, green_spots=spots,
        pixel_um=pixel_um, sharpness_gris=score_gris, sharpness_fluo=score_fluo,
        saturation=saturation, texture_outside=texture_outside,
        warnings=warnings, timings_s=timings, model=segmenter.name,
    )  # fmt: skip


def _describe(image: LoadedImage) -> dict[str, Any]:
    meta = image.info.metadata
    return {
        "fichier": image.info.path.name,
        "format": image.info.format,
        "canal": image.channel,
        "nom_canal": meta.channel_name(image.channel),
        "plan_z": image.z,
        "type_pixel": image.info.dtype,
        "profondeur_bits": image.depth.bits,
        "profondeur_source": image.depth.source,
        "temps_pose_ms": meta.exposure(image.channel),
        "objectif": meta.objective,
        "eclairage": meta.lighting,
    }


def result_to_dict(
    gris: LoadedImage, fluo: LoadedImage, result: PairResult, params: AnalysisParams, version: str
) -> dict[str, Any]:
    """Résultat sérialisable en JSON, avec tout ce qu'il faut pour refaire l'analyse à l'identique."""
    return {
        "total": result.total,
        "positives": result.positives,
        "pct_positives": result.pct_positives,
        "fond": result.background,
        "seuil_effectif": result.threshold,
        "decalage_px": {
            "dy": result.registration.dy,
            "dx": result.registration.dx,
            "statut": result.registration.status,
        },
        "cellules_ecartees": result.excluded,
        "avertissements": [asdict(w) for w in result.warnings],
        "qualite": {
            "nettete_gris": result.sharpness_gris,
            "nettete_fluo": result.sharpness_fluo,
            "saturation_fluo": result.saturation,
            "texture_hors_cellules": result.texture_outside,
        },
        "taille_pixel_um": result.pixel_um,
        "images": {"gris": _describe(gris), "fluo": _describe(fluo)},
        "parametres": asdict(params) | {"area_min_effective": params.effective_area_min},
        "versions": {"fluocount": version, "modele": result.model},
        "durees_s": result.timings_s,
        "cellules": [asdict(c) for c in result.cells],
    }
