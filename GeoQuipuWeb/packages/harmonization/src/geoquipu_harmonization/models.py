"""Modelos y contratos del motor de armonización intercensal (`SPEC-02`)."""

from __future__ import annotations

from enum import StrEnum

import polars as pl
from pydantic import BaseModel, ConfigDict, Field

from geoquipu_core import (
    AnalysisProvenance,
    ComparabilityLevel,
    HarmonizationMode,
    HarmonizationProvenance,
    QualityFlag,
)


class CrosswalkTypeChange(StrEnum):
    """Clasificación de transición territorial entre operativos censales."""

    SIN_CAMBIO = "sin_cambio"
    RECODIFICACION = "recodificacion"
    ESCISION = "escision"
    FUSION = "fusion"
    LIMITE_AJUSTADO = "limite_ajustado"


CROSSWALK_POLARS_SCHEMA: dict[str, pl.DataType] = {
    "crosswalk_id": pl.String(),
    "source_dataset_id": pl.String(),
    "source_geo_id": pl.String(),
    "target_dataset_id": pl.String(),
    "target_geo_id": pl.String(),
    "harmonized_geo_id": pl.String(),
    "peso_area": pl.Float64(),
    "peso_poblacional": pl.Float64(),
    "tipo_cambio": pl.String(),
    "norma_legal": pl.String(),
    "revisado_por": pl.String(),
}


class CrosswalkRow(BaseModel):
    """Fila individual de `ubigeo_crosswalk` (`SPEC-02 §1`)."""

    model_config = ConfigDict(extra="forbid")

    crosswalk_id: str
    source_dataset_id: str
    source_geo_id: str
    target_dataset_id: str
    target_geo_id: str
    harmonized_geo_id: str
    peso_area: float = Field(..., ge=0.0, le=1.000000001)
    peso_poblacional: float = Field(..., ge=0.0, le=1.000000001)
    tipo_cambio: CrosswalkTypeChange
    norma_legal: str | None = None
    revisado_por: str


class HarmonizedComparisonRow(BaseModel):
    """Resultado armonizado por unidad territorial entre dos operativos."""

    model_config = ConfigDict(extra="forbid")

    geo_id: str
    num_from: float | None = None
    den_from: float | None = None
    value_from: float | None = None
    num_to: float | None = None
    den_to: float | None = None
    value_to: float | None = None
    delta_abs: float | None = None
    delta_pp: float | None = None
    cagr: float | None = None
    suppressed: bool = False
    quality_flags: list[QualityFlag] = Field(default_factory=list)


class IntercensalComparisonResult(BaseModel):
    """Salida completa de `apply_crosswalk` con trazabilidad metodológica [SPEC-02 §2.3]."""

    model_config = ConfigDict(extra="forbid")

    crosswalk_id: str
    from_dataset_id: str
    to_dataset_id: str
    metric_id: str
    mode: HarmonizationMode
    comparability: ComparabilityLevel
    years_elapsed: float
    harmonization: HarmonizationProvenance
    provenance: AnalysisProvenance
    rows: list[HarmonizedComparisonRow]
    warnings: list[str] = Field(default_factory=list)
