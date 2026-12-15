"""Modelos de procedencia estadística (`AnalysisProvenance`) y banderas de calidad."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class QualityFlag(StrEnum):
    """Banderas de calidad y confiabilidad adjuntas a celdas y resultados (CONV-00 §5, SPEC-04)."""

    LOW_RELIABILITY = "low_reliability"
    SUPPRESSED = "suppressed"
    CV_REFERENCIAL = "cv_referencial"
    CV_NO_CONFIABLE = "cv_no_confiable"
    NO_COMPARABLE = "no_comparable"
    HOMOLOGADA = "homologada"


class ComparabilityLevel(StrEnum):
    """Niveles de comparabilidad conceptual entre operativos."""

    EXACTA = "exacta"
    HOMOLOGADA = "homologada"
    NO_COMPARABLE = "no_comparable"


class HarmonizationMode(StrEnum):
    """Modos oficiales de armonización territorial intercensal."""

    FRONTERAS_CONSTANTES = "fronteras_constantes"
    REASIGNACION_ESPACIAL = "reasignacion_espacial"


class SpatialWeightsProvenance(BaseModel):
    """Descripción de la matriz de pesos espaciales empleada en el análisis."""

    model_config = ConfigDict(extra="forbid")

    type: str
    islands_policy: str
    n_islands: int = Field(default=0, ge=0)


class HarmonizationProvenance(BaseModel):
    """Trazabilidad de la armonización intercensal aplicada."""

    model_config = ConfigDict(extra="forbid")

    crosswalk_id: str
    mode: HarmonizationMode
    comparability: ComparabilityLevel


class AnalysisProvenance(BaseModel):
    """Objeto obligatorio de procedencia adjunto a todo resultado numérico (SPEC-03 §3)."""

    model_config = ConfigDict(extra="forbid")

    release_id: str
    catalog_version: str
    dataset_id: str
    comparison_dataset_id: str | None = None
    metric_id: str
    metric_version: int = Field(ge=1)
    geo_level: str
    territory_scope: str
    source_table: str
    n_units: int = Field(ge=0)
    n_units_suppressed: int = Field(ge=0)
    n_observations_valid: int = Field(ge=0)
    n_excluded_or_missing: int = Field(ge=0)
    harmonization: HarmonizationProvenance | None = None
    statistical_methods: list[str] = Field(default_factory=list)
    spatial_weights: SpatialWeightsProvenance | None = None
    random_seed: int | None = None
    warnings: list[str] = Field(default_factory=list)
    citation: str
    execution_ms: int = Field(ge=0)


def evaluate_cell_quality(
    n_valid: int,
    *,
    min_cell: int = 10,
    cv_pct: float | None = None,
) -> tuple[bool, list[QualityFlag]]:
    """Evalúa secreto estadístico y banderas de confiabilidad para una celda agregada."""
    flags: list[QualityFlag] = []
    suppressed = n_valid < min_cell
    if suppressed:
        flags.append(QualityFlag.SUPPRESSED)
    elif n_valid < 30:
        flags.append(QualityFlag.LOW_RELIABILITY)

    if cv_pct is not None:
        if cv_pct > 30.0:
            flags.append(QualityFlag.CV_NO_CONFIABLE)
        elif cv_pct > 15.0:
            flags.append(QualityFlag.CV_REFERENCIAL)

    return suppressed, flags
