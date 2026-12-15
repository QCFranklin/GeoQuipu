"""Modelos Pydantic v2 para el catálogo semántico de GeoQuipu [SPEC-03 §1.1]."""

from __future__ import annotations

import json
import re
from datetime import date
from enum import StrEnum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from geoquipu_core import ComparabilityLevel, GeoLevel

_SNAKE_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")


class MetricType(StrEnum):
    """Tipo matemático de la métrica censal o de encuesta."""

    PROPORTION = "proportion"
    RATIO = "ratio"
    COUNT = "count"
    RATE = "rate"
    WEIGHTED_PROPORTION = "weighted_proportion"
    WEIGHTED_MEAN = "weighted_mean"
    WEIGHTED_MEDIAN = "weighted_median"
    WEIGHTED_RATIO = "weighted_ratio"
    WEIGHTED_TOTAL = "weighted_total"


class MetricUnit(StrEnum):
    """Unidad de presentación del indicador."""

    PERCENT = "percent"
    PER_100 = "per_100"
    RATIO = "ratio"
    COUNT = "count"
    YEARS = "years"
    MONETARY_PEN = "monetary_pen"


class MetricDomain(StrEnum):
    """Bloque temático del catálogo."""

    VIVIENDA = "vivienda"
    HOGAR = "hogar"
    NBI = "nbi"
    DEMOGRAFIA = "demografia"
    SALUD = "salud"
    EDUCACION = "educacion"
    POBLACION = "poblacion"
    POBREZA = "pobreza"
    ECONOMIA_INGRESOS = "economia_ingresos"
    EMPLEO = "empleo"
    PROTECCION_SOCIAL = "proteccion_social"


class MetricPolarity(StrEnum):
    """Orientación normativa para lectura e interpretación visual."""

    HIGHER_IS_BETTER = "higher_is_better"
    LOWER_IS_BETTER = "lower_is_better"
    NEUTRAL = "neutral"


class AnalysisUnit(StrEnum):
    """Unidad de análisis de la métrica (corresponde a tabla plana)."""

    VIVIENDA = "vivienda"
    HOGAR = "hogar"
    PERSONA = "persona"


DEFAULT_SOURCE_TABLE: dict[AnalysisUnit, str] = {
    AnalysisUnit.VIVIENDA: "viviendas",
    AnalysisUnit.HOGAR: "hogares_flat",
    AnalysisUnit.PERSONA: "personas_flat",
}


class SqlFractionExpr(BaseModel):
    """Definición declarativa AST-compatible para el numerador y denominador."""

    model_config = ConfigDict(extra="forbid")

    universe: str = Field(..., min_length=1, description="Predicado SQL del universo base")
    numerator: str = Field(..., min_length=1, description="Predicado SQL del numerador")
    denominator: str = Field(..., min_length=1, description="Predicado SQL del denominador")
    source_table: str | None = Field(
        default=None,
        description="Tabla plana de microdatos (se infiere desde entity si se omite)",
    )
    vars_required: list[str] = Field(
        default_factory=list,
        description="Variables censales INEI requeridas en el diccionario de este operativo",
    )
    inherited_vars: list[str] = Field(
        default_factory=list,
        description="Variables heredadas desde tabla padre en ETL (ej. c2p13 en hogares_flat)",
    )

    @field_validator("vars_required", "inherited_vars")
    @classmethod
    def _normalize_var_names(cls, values: list[str]) -> list[str]:
        return [v.strip().lower() for v in values if v.strip()]


class SurveyDatasetDesign(BaseModel):
    """Configuración del diseño muestral complejo para operativos tipo encuesta [SPEC-01 §6]."""

    model_config = ConfigDict(extra="forbid")

    psu_col: str = "conglome"
    strata_col: str = "estrato"
    weight_col: str = "factor07"
    singleton_policy: Literal["center", "scale", "skip", "self_representing"] = "center"
    inferential_levels: list[GeoLevel] = Field(
        default_factory=lambda: [GeoLevel.PAIS, GeoLevel.DEPARTAMENTO],
        min_length=1,
    )


class SurveyMetricExpr(BaseModel):
    """Definición declarativa de una métrica ponderada sobre módulos de encuesta."""

    model_config = ConfigDict(extra="forbid")

    module: str = Field(..., min_length=1, description="Módulo INEI (ej. sumaria, enaho_500)")
    estimator: Literal["proportion", "mean", "median", "ratio", "total"]
    universe: str = Field(default="1 = 1", min_length=1)
    value_expr: str = Field(..., min_length=1)
    denominator_expr: str | None = None
    positive_value: int | float | str = 1
    weight_col: str | None = None
    vars_required: list[str] = Field(default_factory=list)

    @field_validator("vars_required")
    @classmethod
    def _normalize_survey_vars(cls, values: list[str]) -> list[str]:
        return [v.strip().lower() for v in values if v.strip()]


class MetricDatasetAvailability(BaseModel):
    """Disponibilidad y definición de una métrica en un operativo específico."""

    model_config = ConfigDict(extra="forbid")

    disponible: bool = True
    motivo_no_disponible: str | None = None
    universo_descripcion: str = Field(..., min_length=3)
    definicion: SqlFractionExpr | None = None
    definicion_encuesta: SurveyMetricExpr | None = None
    niveles_habilitados: list[GeoLevel] | None = None

    @model_validator(mode="after")
    def _validate_availability_contract(self) -> MetricDatasetAvailability:
        if self.disponible and self.definicion is None and self.definicion_encuesta is None:
            raise ValueError(
                "Una métrica con disponible=true debe declarar "
                "`definicion` o `definicion_encuesta`."
            )
        if self.definicion is not None and self.definicion_encuesta is not None:
            raise ValueError(
                "No se puede declarar `definicion` y `definicion_encuesta` simultáneamente."
            )
        if not self.disponible and not self.motivo_no_disponible:
            raise ValueError(
                "Una métrica con disponible=false debe explicar `motivo_no_disponible`."
            )
        return self


class MetricSpec(BaseModel):
    """Especificación canónica de una métrica certificada [SPEC-03 §1.1]."""

    model_config = ConfigDict(extra="forbid")

    metric_id: str
    version: int = Field(default=1, ge=1)
    nombre: str = Field(..., min_length=3)
    nombre_corto: str = Field(..., min_length=2)
    descripcion: str = Field(..., min_length=10)
    domain: MetricDomain
    entity: AnalysisUnit
    type: MetricType
    unit: MetricUnit
    display_multiplier: float = Field(default=100.0, gt=0.0)
    polarity: MetricPolarity
    secreto_min_cell: int = Field(default=10, ge=1)
    min_denominator_reliable: int = Field(default=30, ge=1)
    nota_ids: list[str] = Field(default_factory=list)
    sinonimos: list[str] = Field(
        default_factory=list,
        description="Sinónimos y términos cotidianos en español peruano para búsqueda ciudadana",
    )
    plain_explanation: str | None = Field(
        default=None,
        description="Explicación en lenguaje ciudadano sin jerga estadística",
    )
    decision_use_cases: list[str] = Field(
        default_factory=list,
        description="Ejemplos concretos de uso para toma de decisiones públicas o privadas",
    )
    interpretation_warnings: list[str] = Field(
        default_factory=list,
        description="Cautelas prácticas de interpretación en lenguaje claro",
    )
    fuente_oficial: str = Field(default="INEI — Censos Nacionales")
    datasets: dict[str, MetricDatasetAvailability] = Field(..., min_length=1)

    @field_validator("sinonimos", "decision_use_cases", "interpretation_warnings")
    @classmethod
    def _normalize_text_lists(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        seen: set[str] = set()
        for item in values:
            text = item.strip()
            if not text:
                continue
            key = text.casefold()
            if key not in seen:
                seen.add(key)
                cleaned.append(text)
        return cleaned

    @field_validator("plain_explanation")
    @classmethod
    def _normalize_plain_explanation(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @field_validator("metric_id")
    @classmethod
    def _validate_metric_id(cls, value: str) -> str:
        if not _SNAKE_ID_RE.match(value):
            raise ValueError(f"metric_id inválido `{value}`: debe ser snake_case ASCII.")
        return value


class MetricCatalogFile(BaseModel):
    """Archivo YAML de métricas por dominio bajo catalog/metrics/."""

    model_config = ConfigDict(extra="forbid")

    domain: MetricDomain
    version: str = Field(default="1.0.0")
    metrics: list[MetricSpec] = Field(..., min_length=1)


class CensusDatasetSpec(BaseModel):
    """Metadatos oficiales de un operativo censal o encuesta bajo catalog/censuses/."""

    model_config = ConfigDict(extra="forbid")

    dataset_id: str
    version: str
    nombre: str = Field(..., min_length=3)
    nombre_corto: str = Field(..., min_length=2)
    fecha_referencia: date
    anio: int = Field(..., ge=1990, le=2100)
    operativo: str = Field(..., min_length=3)
    dataset_kind: Literal["censo", "encuesta"] = Field(
        default="censo",
        description="Tipo de operativo estadístico (censo poblacional o encuesta muestral)",
    )
    fuente_institucion: str = Field(default="INEI")
    universo: str = Field(..., min_length=5)
    microdata_status: str = Field(default="pending_offline_bundle")
    niveles_geograficos: list[GeoLevel] = Field(..., min_length=1)
    tablas_microdatos: dict[str, str] = Field(
        default_factory=lambda: {k.value: v for k, v in DEFAULT_SOURCE_TABLE.items()},
    )
    tabla_agregados: str = Field(default="metric_agregados")
    nota_ids: list[str] = Field(default_factory=list)
    citacion: str = Field(..., min_length=5)
    survey_design: SurveyDatasetDesign | None = None

    @model_validator(mode="after")
    def _validate_survey_design_contract(self) -> CensusDatasetSpec:
        if self.dataset_kind == "encuesta" and self.survey_design is None:
            raise ValueError(
                f"El operativo `{self.dataset_id}` (dataset_kind='encuesta') "
                "debe declarar `survey_design`."
            )
        return self

    @field_validator("dataset_id")
    @classmethod
    def _validate_dataset_id(cls, value: str) -> str:
        if not _SNAKE_ID_RE.match(value):
            raise ValueError(f"dataset_id inválido `{value}`.")
        return value

    def decimal_year(self) -> float:
        """Retorna el año decimal exacto de referencia para cómputo de CAGR."""
        year = self.fecha_referencia.year
        start = date(year, 1, 1)
        end = date(year + 1, 1, 1)
        return year + (self.fecha_referencia - start).days / (end - start).days


class MetricCrosswalkEntry(BaseModel):
    """Regla de comparabilidad intercensal para una métrica [SPEC-02 §2.2]."""

    model_config = ConfigDict(extra="forbid")

    metric_id: str
    comparability: ComparabilityLevel
    motivo: str = Field(..., min_length=5)
    advertencia_usuario: str | None = None
    nota_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _require_warning_when_non_exact(self) -> MetricCrosswalkEntry:
        if self.comparability in {
            ComparabilityLevel.HOMOLOGADA,
            ComparabilityLevel.NO_COMPARABLE,
        } and not (self.advertencia_usuario and self.advertencia_usuario.strip()):
            raise ValueError(
                f"La métrica `{self.metric_id}` con comparabilidad `{self.comparability.value}` "
                "debe declarar `advertencia_usuario` no vacía."
            )
        return self


class MetricCrosswalkFile(BaseModel):
    """Archivo YAML de correspondencia conceptual entre dos operativos."""

    model_config = ConfigDict(extra="forbid")

    crosswalk_id: str
    from_dataset: str
    to_dataset: str
    version: str = Field(default="1.0.0")
    entries: list[MetricCrosswalkEntry] = Field(..., min_length=1)

    @model_validator(mode="after")
    def _unique_metrics(self) -> MetricCrosswalkFile:
        seen: set[str] = set()
        for entry in self.entries:
            if entry.metric_id in seen:
                raise ValueError(f"Entrada duplicada en metric_crosswalk para `{entry.metric_id}`.")
            seen.add(entry.metric_id)
        return self


class SemanticCatalog(BaseModel):
    """Contenedor en memoria del catálogo semántico validado."""

    model_config = ConfigDict(extra="forbid")

    catalog_version: str = "1.0.0"
    censuses: dict[str, CensusDatasetSpec]
    metrics: dict[str, MetricSpec]
    notes: dict[str, str]
    metric_crosswalks: dict[str, MetricCrosswalkFile]

    def get_metric(self, metric_id: str) -> MetricSpec | None:
        return self.metrics.get(metric_id)

    def get_census(self, dataset_id: str) -> CensusDatasetSpec | None:
        return self.censuses.get(dataset_id)

    def get_crosswalk_entry(
        self,
        metric_id: str,
        dataset_a: str,
        dataset_b: str,
    ) -> tuple[MetricCrosswalkFile, MetricCrosswalkEntry] | None:
        """Busca una correspondencia entre dos operativos en cualquier sentido."""
        pair = {dataset_a, dataset_b}
        for cw in self.metric_crosswalks.values():
            if {cw.from_dataset, cw.to_dataset} == pair:
                for entry in cw.entries:
                    if entry.metric_id == metric_id:
                        return cw, entry
        return None


def export_json_schemas(output_dir: Path) -> list[Path]:
    """Exporta JSON Schema v2020-12 para los YAML del catálogo semántico."""
    output_dir.mkdir(parents=True, exist_ok=True)
    targets: list[tuple[str, type[BaseModel]]] = [
        ("metric.schema.json", MetricCatalogFile),
        ("census.schema.json", CensusDatasetSpec),
        ("metric_crosswalk.schema.json", MetricCrosswalkFile),
    ]
    written: list[Path] = []
    for filename, model_cls in targets:
        path = output_dir / filename
        schema_json = json.dumps(model_cls.model_json_schema(), ensure_ascii=False, indent=2)
        path.write_text(f"{schema_json}\n", encoding="utf-8")
        written.append(path)
    return written
