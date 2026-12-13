"""Réglages d'un projet : les mêmes pour toutes ses conditions."""

from __future__ import annotations

from typing import Literal

from fluocount.pipeline.classify import ThresholdParams
from fluocount.pipeline.run import AnalysisParams
from fluocount.pipeline.segment import SegmentParams
from pydantic import BaseModel, ConfigDict, Field, model_validator


class DetectionParams(BaseModel):
    """Demandent une nouvelle analyse quand ils changent."""

    model_config = ConfigDict(extra="forbid")

    diameter: float | None = Field(None, gt=3, le=2000)
    area_min: int | None = Field(None, ge=0)
    area_max: int | None = Field(None, gt=0)
    exclude_border: bool = True
    flow_threshold: float = Field(0.8, ge=0, le=3)
    cellprob_threshold: float = Field(-2.0, ge=-6, le=6)
    max_shift_px: int = Field(50, ge=0, le=500)
    pixel_um: float | None = Field(None, gt=0, le=100)


class ProjectParams(DetectionParams):
    """Les trois derniers s'appliquent instantanément, sans nouvelle analyse."""

    method: Literal["ratio_fond", "absolu", "otsu"] = "ratio_fond"
    k: float = Field(ThresholdParams.k, gt=0, le=100)
    value: float | None = Field(None, ge=0)

    @model_validator(mode="after")
    def _value_needed(self) -> ProjectParams:
        if self.method == "absolu" and self.value is None:
            raise ValueError("La méthode « absolu » demande une valeur de seuil.")
        return self

    def detection(self) -> DetectionParams:
        return DetectionParams(**{name: getattr(self, name) for name in DetectionParams.model_fields})

    def threshold(self) -> ThresholdParams:
        return ThresholdParams(self.method, self.k, self.value)


def to_analysis_params(params: DetectionParams) -> AnalysisParams:
    return AnalysisParams(
        segment=SegmentParams(params.diameter, params.flow_threshold, params.cellprob_threshold),
        area_min=params.area_min,
        area_max=params.area_max,
        exclude_border=params.exclude_border,
        max_shift_px=params.max_shift_px,
        pixel_um=params.pixel_um,
    )
