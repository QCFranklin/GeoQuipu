"""Contratos compartidos de ejecución estadística y trazabilidad [ARCH-03]."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from geoquipu_core.provenance import AnalysisProvenance, HarmonizationProvenance

ExecutionMode = Literal["sync", "job"]


class AnalysisContext(BaseModel):
    """Contexto inmutable necesario para ejecutar y trazar operaciones estadísticas."""

    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True)

    release_id: str = "dr-dev-r0"
    catalog_version: str = "0.1.0"
    dataset_id: str = "censo_2017"
    comparison_dataset_id: str | None = None
    metric_id: str = "custom"
    metric_version: int = Field(default=1, ge=1)
    geo_level: str = "distrito"
    territory_scope: str = "nacional"
    source_table: str = "agregados_distrito"
    citation: str = "INEI — Censos Nacionales"
    min_cell: int = Field(default=10, ge=1)
    random_seed: int = 42
    harmonization: HarmonizationProvenance | None = None
    weights: object | None = Field(default=None, exclude=True)
    weights_spec: dict[str, object] | None = None


class OperationCostEstimate(BaseModel):
    """Estimación previa de costo computacional y modo de ejecución [ARCH-03 §2]."""

    model_config = ConfigDict(extra="forbid")

    operation: str
    n_units: int = Field(ge=0)
    mode: ExecutionMode
    estimated_seconds: float = Field(ge=0.0)
    estimated_memory_mb: float = Field(ge=0.0)
    max_sync_units: int | None = Field(default=None, ge=1)
    max_job_units: int | None = Field(default=None, ge=1)
    reason: str | None = None


class OperationSummary(BaseModel):
    """Resumen base extensible de resultados estadísticos."""

    model_config = ConfigDict(extra="forbid")

    operation: str
    n_units: int = Field(ge=0)
    n_valid: int = Field(default=0, ge=0)
    n_suppressed: int = Field(default=0, ge=0)
    n_low_reliability: int = Field(default=0, ge=0)


class OperationResult[SummaryT, RowT](BaseModel):
    """Contenedor uniforme de salida estadística con procedencia obligatoria [ARCH-03 §1]."""

    model_config = ConfigDict(extra="forbid")

    values: list[RowT]
    summary: SummaryT
    warnings: list[str] = Field(default_factory=list)
    provenance: AnalysisProvenance
    cache_key: str | None = None
    cost_estimate: OperationCostEstimate | None = None


def _normalize_params_for_cache(params: Mapping[str, object] | BaseModel) -> dict[str, object]:
    raw_dict: Mapping[str, object] = (
        params.model_dump(mode="json") if isinstance(params, BaseModel) else params
    )
    return {str(k): v for k, v in sorted(raw_dict.items(), key=lambda item: str(item[0]))}


def build_analysis_cache_key(
    *,
    release_id: str,
    operation: str,
    params: Mapping[str, object] | BaseModel,
    dataset_id: str,
    geo_level: str,
    territory_scope: str,
    metric_id: str = "custom",
) -> str:
    """Calcula la clave determinista SHA-256 de caché para una operación [ARCH-03 §1]."""
    payload: dict[str, object] = {
        "release_id": release_id,
        "operation": operation,
        "params": _normalize_params_for_cache(params),
        "dataset_id": dataset_id,
        "geo_level": geo_level,
        "territory_scope": territory_scope,
        "metric_id": metric_id,
    }
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
