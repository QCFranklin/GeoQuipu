"""Ejecutores sobre ClickHouse y DuckDB con secreto estadístico, Wilson CI y provenance."""

from __future__ import annotations

import math
import time
from collections.abc import Iterable
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from geoquipu_core import (
    AnalysisProvenance,
    GeoLevel,
    QualityFlag,
    evaluate_cell_quality,
    get_settings,
)
from geoquipu_semantic.compiler import CompiledQuery, QueryMode, compile_metric
from geoquipu_semantic.schema.models import (
    MetricSpec,
    MetricType,
    SemanticCatalog,
)

_WILSON_Z_95 = 1.959963984540054


def wilson_ci_95(numerator: float, denominator: float) -> tuple[float, float] | tuple[None, None]:
    """Intervalo de confianza de Wilson al 95 % para una proporción en [0, 1]."""
    if denominator <= 0.0:
        return None, None
    p_hat = min(1.0, max(0.0, numerator / denominator))
    z2 = _WILSON_Z_95 * _WILSON_Z_95
    n = denominator
    denom = 1.0 + z2 / n
    center = (p_hat + z2 / (2.0 * n)) / denom
    radicand = (p_hat * (1.0 - p_hat) / n) + (z2 / (4.0 * n * n))
    margin = (_WILSON_Z_95 / denom) * math.sqrt(max(0.0, radicand))
    return max(0.0, center - margin), min(1.0, center + margin)


class MetricCell(BaseModel):
    """Resultado estadístico por unidad territorial tras evaluar secreto y confiabilidad."""

    model_config = ConfigDict(extra="forbid")

    geo_id: str
    parent_geo_id: str | None = None
    num: float | None = None
    den: float | None = None
    value: float | None = None
    display_value: float | None = None
    ci_low: float | None = None
    ci_high: float | None = None
    suppressed: bool = False
    quality_flags: list[QualityFlag] = Field(default_factory=list)


class MetricQueryResult(BaseModel):
    """Respuesta completa de una consulta semántica con AnalysisProvenance."""

    model_config = ConfigDict(extra="forbid")

    dataset_id: str
    metric_id: str
    geo_level: GeoLevel
    unit: str
    display_multiplier: float
    rows: list[MetricCell]
    provenance: AnalysisProvenance
    query_hash: str
    compiled_sql: str


class RawAggregateRow(BaseModel):
    """Conteo aditivo interno para materialización ETL (sin supresión de salida)."""

    model_config = ConfigDict(extra="forbid")

    geo_id: str
    parent_geo_id: str | None = None
    num: float
    den: float
    n_excluded: int


def _evaluate_rows(
    *,
    catalog: SemanticCatalog,
    compiled: CompiledQuery,
    raw_rows: Iterable[tuple[Any, Any, Any, Any, Any]],
    elapsed_ms: int,
    release_id: str | None = None,
    min_cell: int | None = None,
) -> MetricQueryResult:
    settings = get_settings()
    resolved_release = release_id or settings.geoquipu_data_release
    metric: MetricSpec = catalog.metrics[compiled.metric_id]
    census = catalog.censuses[compiled.dataset_id]
    effective_min_cell = max(
        metric.secreto_min_cell,
        min_cell if min_cell is not None else settings.geoquipu_min_cell,
    )

    cells: list[MetricCell] = []
    n_suppressed = 0
    total_valid = 0
    total_excluded = 0

    for geo_id, parent_geo_id, raw_num, raw_den, raw_excl in raw_rows:
        num = float(raw_num or 0.0)
        den = float(raw_den or 0.0)
        excl = int(raw_excl or 0)
        total_valid += round(den)
        total_excluded += excl

        n_int = int(den)
        suppressed, flags = evaluate_cell_quality(n_int, min_cell=effective_min_cell)
        if suppressed:
            n_suppressed += 1
            cells.append(
                MetricCell(
                    geo_id=str(geo_id),
                    parent_geo_id=str(parent_geo_id) if parent_geo_id is not None else None,
                    suppressed=True,
                    quality_flags=flags,
                )
            )
            continue

        value = (num / den) if den > 0.0 else None
        display_value = (value * metric.display_multiplier) if value is not None else None
        if metric.type == MetricType.PROPORTION:
            ci_low, ci_high = wilson_ci_95(num, den)
        else:
            ci_low, ci_high = None, None

        cells.append(
            MetricCell(
                geo_id=str(geo_id),
                parent_geo_id=str(parent_geo_id) if parent_geo_id is not None else None,
                num=num,
                den=den,
                value=value,
                display_value=display_value,
                ci_low=ci_low,
                ci_high=ci_high,
                suppressed=False,
                quality_flags=flags,
            )
        )

    methods = ["additive_ratio"]
    if metric.type == MetricType.PROPORTION:
        methods.append("wilson_ci_95")

    warnings: list[str] = []
    if n_suppressed > 0:
        warnings.append(
            f"{n_suppressed} unidad(es) suprimida(s) por secreto estadístico "
            f"(den < {effective_min_cell})."
        )
    if census.microdata_status == "pending_offline_bundle" and compiled.mode == "aggregated":
        warnings.append(
            "Dataset cargado desde agregados/paquete parcial mientras se incorporan "
            "microdatos offline completos."
        )

    provenance = AnalysisProvenance(
        release_id=resolved_release,
        catalog_version=catalog.catalog_version,
        dataset_id=compiled.dataset_id,
        metric_id=compiled.metric_id,
        metric_version=metric.version,
        geo_level=compiled.geo_level.value,
        territory_scope=compiled.parent_geo_id or "pais:PER",
        source_table=compiled.source_table,
        n_units=len(cells),
        n_units_suppressed=n_suppressed,
        n_observations_valid=total_valid,
        n_excluded_or_missing=total_excluded,
        statistical_methods=methods,
        warnings=warnings,
        citation=census.citacion,
        execution_ms=max(0, elapsed_ms),
    )

    return MetricQueryResult(
        dataset_id=compiled.dataset_id,
        metric_id=compiled.metric_id,
        geo_level=compiled.geo_level,
        unit=metric.unit.value,
        display_multiplier=metric.display_multiplier,
        rows=cells,
        provenance=provenance,
        query_hash=compiled.query_hash,
        compiled_sql=compiled.sql,
    )


def execute_metric_clickhouse(
    catalog: SemanticCatalog,
    client: Any,
    dataset_id: str,
    metric_id: str,
    geo_level: GeoLevel | str,
    parent_geo_id: str | None = None,
    *,
    mode: QueryMode = "auto",
    release_id: str | None = None,
    min_cell: int | None = None,
) -> MetricQueryResult:
    """Compila y ejecuta la métrica en ClickHouse aplicando secreto e IC de Wilson."""
    compiled = compile_metric(
        catalog,
        dataset_id,
        metric_id,
        geo_level,
        parent_geo_id,
        dialect="clickhouse",
        mode=mode,
    )
    t0 = time.perf_counter()
    res = client.query(compiled.sql)
    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    return _evaluate_rows(
        catalog=catalog,
        compiled=compiled,
        raw_rows=res.result_rows,
        elapsed_ms=elapsed_ms,
        release_id=release_id,
        min_cell=min_cell,
    )


def execute_metric_duckdb(
    catalog: SemanticCatalog,
    conn: Any,
    dataset_id: str,
    metric_id: str,
    geo_level: GeoLevel | str,
    parent_geo_id: str | None = None,
    *,
    mode: QueryMode = "auto",
    release_id: str | None = None,
    min_cell: int | None = None,
) -> MetricQueryResult:
    """Compila y ejecuta la métrica en DuckDB aplicando secreto e IC de Wilson."""
    compiled = compile_metric(
        catalog,
        dataset_id,
        metric_id,
        geo_level,
        parent_geo_id,
        dialect="duckdb",
        mode=mode,
    )
    t0 = time.perf_counter()
    rows = conn.execute(compiled.sql).fetchall()
    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    return _evaluate_rows(
        catalog=catalog,
        compiled=compiled,
        raw_rows=rows,
        elapsed_ms=elapsed_ms,
        release_id=release_id,
        min_cell=min_cell,
    )


def execute_raw_aggregates_duckdb(
    catalog: SemanticCatalog,
    conn: Any,
    dataset_id: str,
    metric_id: str,
    geo_level: GeoLevel | str,
    *,
    mode: QueryMode = "microdata",
) -> list[RawAggregateRow]:
    """Ejecuta conteos aditivos sin supresión para materialización ETL de agregados."""
    compiled = compile_metric(
        catalog,
        dataset_id,
        metric_id,
        geo_level,
        dialect="duckdb",
        mode=mode,
    )
    rows = conn.execute(compiled.sql).fetchall()
    return [
        RawAggregateRow(
            geo_id=str(geo_id),
            parent_geo_id=str(parent_geo_id) if parent_geo_id is not None else None,
            num=float(num or 0.0),
            den=float(den or 0.0),
            n_excluded=int(n_excl or 0),
        )
        for geo_id, parent_geo_id, num, den, n_excl in rows
    ]
