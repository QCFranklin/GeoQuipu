"""Contratos Pydantic compartidos por routers REST, herramientas QuipuBot y MCP."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from geoquipu_api.deps import TerritoryEntry, TerritoryMatch
from geoquipu_core import (
    AnalysisProvenance,
    ComparabilityLevel,
    GeoLevel,
    HarmonizationMode,
    OperationCostEstimate,
    QualityFlag,
)
from geoquipu_harmonization import HarmonizedComparisonRow


class HealthResponse(BaseModel):
    """Estado de salud de la API y dependencias principales."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok", "degraded"]
    release_id: str
    catalog_version: str
    clickhouse_ok: bool
    valkey_ok: bool


class DatasetInfo(BaseModel):
    """Resumen público de un operativo censal/encuesta registrado en catálogo."""

    model_config = ConfigDict(extra="forbid")

    dataset_id: str
    version: str
    nombre: str
    nombre_corto: str
    fecha_referencia: str
    anio: int
    operativo: str
    dataset_kind: Literal["censo", "encuesta"] = "censo"
    fuente_institucion: str
    universo: str
    microdata_status: str
    niveles_geograficos: list[GeoLevel]
    citacion: str


class MetricSummaryItem(BaseModel):
    """Entrada resumida de métrica del catálogo semántico."""

    model_config = ConfigDict(extra="forbid")

    metric_id: str
    version: int
    nombre: str
    nombre_corto: str
    descripcion: str
    domain: str
    entity: str
    type: str
    unit: str
    display_multiplier: float
    polarity: str
    datasets_disponibles: list[str]
    sinonimos: list[str] = Field(default_factory=list)
    plain_explanation: str | None = None
    comparabilidad: ComparabilityLevel | None = None
    crosswalk_motivo: str | None = None
    score: float | None = None


class MetricDatasetDetail(BaseModel):
    """Detalle de disponibilidad y definición de una métrica en un operativo."""

    model_config = ConfigDict(extra="forbid")

    dataset_id: str
    disponible: bool
    universo_descripcion: str | None = None
    motivo_no_disponible: str | None = None
    niveles_habilitados: list[GeoLevel] | None = None
    vars_required: list[str] = Field(default_factory=list)
    universe_sql: str | None = None
    numerator_sql: str | None = None
    denominator_sql: str | None = None


class MetricDetail(BaseModel):
    """Ficha metodológica completa de una métrica (alimenta `/metodologia` y herramienta 7)."""

    model_config = ConfigDict(extra="forbid")

    metric_id: str
    version: int
    nombre: str
    nombre_corto: str
    descripcion: str
    domain: str
    entity: str
    type: str
    unit: str
    display_multiplier: float
    polarity: str
    nota_ids: list[str]
    notas_markdown: dict[str, str]
    sinonimos: list[str] = Field(default_factory=list)
    plain_explanation: str | None = None
    decision_use_cases: list[str] = Field(default_factory=list)
    interpretation_warnings: list[str] = Field(default_factory=list)
    datasets: list[MetricDatasetDetail]
    comparabilidad: ComparabilityLevel | None = None
    crosswalk_motivo: str | None = None
    advertencia_comparabilidad: str | None = None


class MethodologyNoteResponse(BaseModel):
    """Respuesta unificada de notas metodológicas para UI, QuipuBot y MCP."""

    model_config = ConfigDict(extra="forbid")

    metric_id: str | None = None
    nota_id: str | None = None
    markdown: str
    nota_ids: list[str] = Field(default_factory=list)
    comparability: ComparabilityLevel | None = None


class TerritoryResolveResponse(BaseModel):
    """Resultado de desambiguación territorial sobre `diccionario_geografico`."""

    model_config = ConfigDict(extra="forbid")

    query: str
    dataset_id: str
    geo_level: str | None = None
    ambiguous: bool
    selected_geo_id: str | None = None
    candidates: list[TerritoryMatch]


class TerritoryOfficialCounts(BaseModel):
    """Conteos censales oficiales por unidad territorial."""

    model_config = ConfigDict(extra="forbid")

    pob_censada: int | None = None
    hogares: int | None = None
    viviendas_empadronadas: int | None = None
    source_mode: str | None = None


class TerritoryProfile(BaseModel):
    """Ficha completa territorial (`GET /api/v1/territory/{geo_id}`)."""

    model_config = ConfigDict(extra="forbid")

    dataset_id: str
    territory: TerritoryEntry
    ancestors: list[TerritoryEntry]
    children_count: int
    children_sample: list[TerritoryEntry]
    official_counts: TerritoryOfficialCounts
    provenance: AnalysisProvenance


class IndicatorQueryRequest(BaseModel):
    """Solicitud de consulta certificada sobre un único operativo (`SPEC-03 §2`)."""

    model_config = ConfigDict(extra="forbid")

    dataset_id: str
    metric_id: str
    geo_level: GeoLevel = GeoLevel.DISTRITO
    parent_geo_id: str | None = None
    methods: list[Literal["wilson_ci", "empirical_bayes"]] = Field(
        default_factory=lambda: ["wilson_ci"]
    )
    mode: Literal["auto", "microdata", "aggregated"] = "auto"


class IndicatorRow(BaseModel):
    """Fila territorial devuelta por `/api/v1/query/indicator`."""

    model_config = ConfigDict(extra="forbid")

    geo_id: str
    parent_geo_id: str | None = None
    nombre: str | None = None
    num: float | None = None
    den: float | None = None
    value: float | None = None
    display_value: float | None = None
    ci_low: float | None = None
    ci_high: float | None = None
    eb_value: float | None = None
    suppressed: bool = False
    quality_flags: list[QualityFlag] = Field(default_factory=list)


class IndicatorSummaryStats(BaseModel):
    """Resumen compacto de distribución para QuipuBot (el LLM no ve tablas gigantes)."""

    model_config = ConfigDict(extra="forbid")

    n_units: int
    n_valid: int
    n_suppressed: int
    min_value: float | None = None
    q25_value: float | None = None
    median_value: float | None = None
    q75_value: float | None = None
    max_value: float | None = None
    top_5: list[dict[str, Any]] = Field(default_factory=list)
    bottom_5: list[dict[str, Any]] = Field(default_factory=list)


class IndicatorQueryResponse(BaseModel):
    """Respuesta completa de consulta certificada con `AnalysisProvenance`."""

    model_config = ConfigDict(extra="forbid")

    dataset_id: str
    metric_id: str
    geo_level: GeoLevel
    unit: str
    display_multiplier: float
    rows: list[IndicatorRow]
    summary: IndicatorSummaryStats
    provenance: AnalysisProvenance
    query_hash: str


class IntercensalQueryRequest(BaseModel):
    """Solicitud de comparación intercensal armonizada (`SPEC-03 §2`)."""

    model_config = ConfigDict(extra="forbid")

    metric_canonical_id: str
    dataset_a: str = "censo_2017"
    dataset_b: str = "censo_2025"
    geo_level: GeoLevel = GeoLevel.DISTRITO
    parent_geo_id: str | None = None
    mode: HarmonizationMode = HarmonizationMode.FRONTERAS_CONSTANTES
    weight_col: Literal["peso_poblacional", "peso_area"] = "peso_poblacional"


class IntercensalSummaryStats(BaseModel):
    """Resumen compacto de comparación intercensal para QuipuBot."""

    model_config = ConfigDict(extra="forbid")

    n_units: int
    n_valid: int
    n_suppressed: int
    median_delta_pp: float | None = None
    min_delta_pp: float | None = None
    max_delta_pp: float | None = None
    median_cagr: float | None = None
    top_gains: list[dict[str, Any]] = Field(default_factory=list)
    top_declines: list[dict[str, Any]] = Field(default_factory=list)


class IntercensalQueryResponse(BaseModel):
    """Respuesta completa de comparación intercensal armonizada."""

    model_config = ConfigDict(extra="forbid")

    crosswalk_id: str
    metric_id: str
    dataset_a: str
    dataset_b: str
    mode: HarmonizationMode
    comparability: ComparabilityLevel
    years_elapsed: float
    rows: list[HarmonizedComparisonRow]
    summary: IntercensalSummaryStats
    provenance: AnalysisProvenance


class ClassicStatsRequest(BaseModel):
    """Solicitud de análisis estadístico clásico (`POST /api/v1/stats/classic`)."""

    model_config = ConfigDict(extra="forbid")

    operation: Literal["wilson_ci", "empirical_bayes"]
    params: dict[str, Any] = Field(default_factory=dict)
    rows: list[dict[str, Any]] | None = None
    dataset_id: str | None = None
    metric_id: str | None = None
    agg_ratio: Literal["hogares_sobre_pob", "viviendas_sobre_pob"] | None = None
    geo_level: GeoLevel = GeoLevel.DISTRITO
    parent_geo_id: str | None = None


class SpatialStatsRequest(BaseModel):
    """Solicitud de análisis espacial (`POST /api/v1/stats/spatial`)."""

    model_config = ConfigDict(extra="forbid")

    operation: Literal["moran_global", "lisa_local"]
    params: dict[str, Any] = Field(default_factory=dict)
    rows: list[dict[str, Any]] | None = None
    dataset_id: str | None = None
    metric_id: str | None = None
    agg_field: Literal[
        "pob_censada",
        "hogares",
        "viviendas_empadronadas",
        "hogares_sobre_pob",
        "viviendas_sobre_pob",
    ] | None = None
    geo_level: GeoLevel = GeoLevel.DISTRITO
    parent_geo_id: str | None = None
    force_job: bool = False


class JobQueuedResponse(BaseModel):
    """Respuesta HTTP 202 cuando una operación pesada se encola en Dramatiq."""

    model_config = ConfigDict(extra="forbid")

    job_id: str
    status: Literal["queued", "running", "done", "failed"] = "queued"
    operation: str
    cost_estimate: OperationCostEstimate


class JobStatusResponse(BaseModel):
    """Estado de un trabajo en segundo plano (`GET /api/v1/jobs/{job_id}`)."""

    model_config = ConfigDict(extra="forbid")

    job_id: str
    status: Literal["queued", "running", "done", "failed"]
    progress: int = Field(ge=0, le=100)
    operation: str
    result: dict[str, Any] | None = None
    error: str | None = None
    created_at: str
    updated_at: str


class DecisionTrustInfo(BaseModel):
    """Semáforo legible de confianza y cautelas ciudadanas."""

    model_config = ConfigDict(extra="forbid")

    trust_level: Literal["alta", "media", "precaucion"]
    badge_label: str
    plain_warnings: list[str] = Field(default_factory=list)


class TerritoryRankRequest(BaseModel):
    """Solicitud de ranking territorial por confiabilidad (`POST /api/v1/decision/rank`)."""

    model_config = ConfigDict(extra="forbid")

    dataset_id: str = "censo_2025"
    metric_id: str
    geo_level: GeoLevel = GeoLevel.DISTRITO
    parent_geo_id: str | None = None
    goal: Literal["highest_need", "best_performing", "highest", "lowest"] = "highest_need"
    limit: int = Field(default=10, ge=1, le=50)
    exclude_unreliable: bool = True


class RankedTerritoryItem(BaseModel):
    """Elemento rankeado con brecha frente a la referencia del ámbito y semáforo."""

    model_config = ConfigDict(extra="forbid")

    rank: int = Field(ge=1)
    geo_id: str
    nombre: str
    display_value: float
    ci_low: float | None = None
    ci_high: float | None = None
    gap_vs_reference: float | None = None
    quality_flags: list[QualityFlag] = Field(default_factory=list)
    trust_level: Literal["alta", "media", "precaucion"] = "alta"


class TerritoryRankResponse(BaseModel):
    """Respuesta de ranking territorial orientada a decisiones."""

    model_config = ConfigDict(extra="forbid")

    dataset_id: str
    dataset_kind: Literal["censo", "encuesta"]
    metric_id: str
    metric_name: str
    unit: str
    requested_geo_level: GeoLevel
    resolved_geo_level: GeoLevel
    level_adjusted: bool = False
    goal: str
    sort_direction: Literal["desc", "asc"]
    reference_label: str
    reference_value: float | None = None
    excluded_unreliable_count: int = 0
    excluded_suppressed_count: int = 0
    items: list[RankedTerritoryItem]
    plain_summary: str
    trust: DecisionTrustInfo
    provenance: AnalysisProvenance


class TerritoryBenchmarkRequest(BaseModel):
    """Solicitud de benchmark territorial jerárquico (`POST /api/v1/decision/benchmark`)."""

    model_config = ConfigDict(extra="forbid")

    dataset_id: str = "censo_2025"
    metric_id: str
    focus_geo_id: str


class BenchmarkReference(BaseModel):
    """Nivel de referencia jerárquica (provincia, departamento o país)."""

    model_config = ConfigDict(extra="forbid")

    geo_level: str
    geo_id: str
    nombre: str
    display_value: float | None = None
    ci_low: float | None = None
    ci_high: float | None = None
    delta_vs_ref: float | None = None
    comparison_status: Literal[
        "above_reference",
        "below_reference",
        "indistinguishable",
        "unavailable",
    ] = "unavailable"


class TerritoryBenchmarkResponse(BaseModel):
    """Comparación determinista de un territorio frente a provincia, departamento y país."""

    model_config = ConfigDict(extra="forbid")

    dataset_id: str
    dataset_kind: Literal["censo", "encuesta"]
    metric_id: str
    metric_name: str
    unit: str
    focus_geo_id: str
    focus_nombre: str
    requested_geo_level: GeoLevel
    resolved_geo_level: GeoLevel
    level_adjusted: bool = False
    focus_value: float | None = None
    ci_low: float | None = None
    ci_high: float | None = None
    references: list[BenchmarkReference]
    plain_summary: str
    trust: DecisionTrustInfo
    provenance: AnalysisProvenance


class DecisionBriefRequest(BaseModel):
    """Solicitud de ficha multidimensional censal 2025 con trayectoria 2017↔2025."""

    model_config = ConfigDict(extra="forbid")

    focus_geo_id: str
    dataset_id: str = "censo_2025"
    compare_dataset_id: str | None = "censo_2017"
    metric_ids: list[str] = Field(default_factory=list)


class DecisionBriefMetricEntry(BaseModel):
    """Indicador individual dentro de una ficha multidimensional de decisión."""

    model_config = ConfigDict(extra="forbid")

    dataset_id: str
    metric_id: str
    metric_name: str
    unit: str
    geo_level: str
    geo_id: str
    territory_name: str
    display_value: float | None = None
    ci_low: float | None = None
    ci_high: float | None = None
    national_value: float | None = None
    delta_pp_2017_2025: float | None = None
    comparability: str | None = None
    plain_explanation: str | None = None
    trust: DecisionTrustInfo
    citation: str


class DecisionBriefResponse(BaseModel):
    """Ficha de decisión multidimensional sobre Censos 2017 y 2025."""

    model_config = ConfigDict(extra="forbid")

    focus_geo_id: str
    focus_nombre: str
    focus_level: str
    department_geo_id: str | None = None
    department_nombre: str | None = None
    dataset_id: str
    compare_dataset_id: str | None = None
    census_indicators: list[DecisionBriefMetricEntry] = Field(default_factory=list)
    plain_caveats: list[str] = Field(default_factory=list)
    suggested_followups: list[str] = Field(default_factory=list)
    provenances: list[AnalysisProvenance] = Field(default_factory=list)
