"""Preparación de entradas y despacho de jobs para `analysis_service`."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from dramatiq.brokers.stub import StubBroker

from geoquipu_api.deps import AppContainer
from geoquipu_api.jobs.broker import get_broker, job_storage_key
from geoquipu_api.services.contracts import (
    ClassicStatsRequest,
    IndicatorQueryRequest,
    JobQueuedResponse,
    JobStatusResponse,
    SpatialStatsRequest,
)
from geoquipu_api.services.indicator_service import query_indicator
from geoquipu_api.services.official_aggregates_service import fetch_official_aggregate_series
from geoquipu_core import (
    AnalysisContext,
    AnalysisPreconditionFailedError,
    GeoLevel,
    OperationCostEstimate,
    build_analysis_cache_key,
)
from geoquipu_stats_classic import EmpiricalBayesParams, WilsonParams
from geoquipu_stats_spatial import LisaParams, MoranGlobalParams, estimate_spatial_cost


def resolve_gal_path(
    container: AppContainer,
    dataset_id: str,
    geo_level: GeoLevel,
    weights_type: str,
) -> Path | None:
    if weights_type not in {"queen", "rook"}:
        return None
    candidates = [
        container.release_dir
        / dataset_id
        / "weights"
        / f"{geo_level.value}_{weights_type}_knn1.gal",
        container.release_dir / dataset_id / "weights" / f"{geo_level.value}_{weights_type}.gal",
    ]
    for path in candidates:
        if path.is_file():
            return path
    return None


def prepare_classic_inputs(
    container: AppContainer,
    req: ClassicStatsRequest,
) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, Any], str]:
    dataset_id = req.dataset_id or "censo_2017"
    if req.rows is not None:
        rows = [dict(r) for r in req.rows]
        metric_id = req.metric_id or "custom"
        source_table = "payload_inline"
        citation = "INEI — Censos Nacionales"
        metric_version = 1
    elif req.agg_ratio is not None:
        rows, prov = fetch_official_aggregate_series(
            container,
            dataset_id=dataset_id,
            geo_level=req.geo_level,
            agg_field=req.agg_ratio,
            parent_geo_id=req.parent_geo_id,
        )
        metric_id = prov.metric_id
        source_table = prov.source_table
        citation = prov.citation
        metric_version = prov.metric_version
    elif req.metric_id is not None:
        ind = query_indicator(
            container,
            IndicatorQueryRequest(
                dataset_id=dataset_id,
                metric_id=req.metric_id,
                geo_level=req.geo_level,
                parent_geo_id=req.parent_geo_id,
                methods=["wilson_ci"],
            ),
        )
        rows = [r.model_dump(mode="json") for r in ind.rows]
        metric_id = req.metric_id
        source_table = ind.provenance.source_table
        citation = ind.provenance.citation
        metric_version = ind.provenance.metric_version
    else:
        raise AnalysisPreconditionFailedError(
            "Debe proporcionar `rows`, `agg_ratio` o `(dataset_id, metric_id)` "
            "para análisis clásico."
        )

    params_model = (
        WilsonParams.model_validate(req.params)
        if req.operation == "wilson_ci"
        else EmpiricalBayesParams.model_validate(req.params)
    )
    ctx = AnalysisContext(
        release_id=container.settings.geoquipu_data_release,
        catalog_version=container.catalog.catalog_version,
        dataset_id=dataset_id,
        metric_id=metric_id,
        metric_version=metric_version,
        geo_level=req.geo_level.value,
        territory_scope=req.parent_geo_id or "pais:PER",
        source_table=source_table,
        citation=citation,
        min_cell=container.settings.geoquipu_min_cell,
    )
    cache_key = build_analysis_cache_key(
        release_id=ctx.release_id,
        operation=req.operation,
        params={**params_model.model_dump(mode="json"), "n_rows": len(rows)},
        dataset_id=ctx.dataset_id,
        geo_level=ctx.geo_level,
        territory_scope=ctx.territory_scope,
        metric_id=ctx.metric_id,
    )
    return rows, params_model.model_dump(mode="json"), ctx.model_dump(mode="json"), cache_key


def prepare_spatial_inputs(
    container: AppContainer,
    req: SpatialStatsRequest,
) -> tuple[
    list[dict[str, Any]],
    dict[str, Any],
    dict[str, Any],
    str | None,
    str,
    OperationCostEstimate,
]:
    dataset_id = req.dataset_id or "censo_2017"
    if req.rows is not None:
        rows = [dict(r) for r in req.rows]
        metric_id = req.metric_id or "custom"
        source_table = "payload_inline"
        citation = "INEI — Censos Nacionales"
        metric_version = 1
    elif req.agg_field is not None:
        rows, prov = fetch_official_aggregate_series(
            container,
            dataset_id=dataset_id,
            geo_level=req.geo_level,
            agg_field=req.agg_field,
            parent_geo_id=req.parent_geo_id,
        )
        metric_id = prov.metric_id
        source_table = prov.source_table
        citation = prov.citation
        metric_version = prov.metric_version
    elif req.metric_id is not None:
        ind = query_indicator(
            container,
            IndicatorQueryRequest(
                dataset_id=dataset_id,
                metric_id=req.metric_id,
                geo_level=req.geo_level,
                parent_geo_id=req.parent_geo_id,
                methods=["wilson_ci"],
            ),
        )
        rows = [r.model_dump(mode="json") for r in ind.rows]
        metric_id = req.metric_id
        source_table = ind.provenance.source_table
        citation = ind.provenance.citation
        metric_version = ind.provenance.metric_version
    else:
        raise AnalysisPreconditionFailedError(
            "Debe proporcionar `rows`, `agg_field` o `(dataset_id, metric_id)` "
            "para análisis espacial."
        )

    params_model = (
        MoranGlobalParams.model_validate(req.params)
        if req.operation == "moran_global"
        else LisaParams.model_validate(req.params)
    )
    for row in rows:
        if row.get("lon") is None or row.get("lat") is None:
            entry = container.territory_index.get(dataset_id, str(row.get("geo_id", "")))
            if entry is not None and entry.lon is not None and entry.lat is not None:
                row["lon"] = entry.lon
                row["lat"] = entry.lat

    weights_type = params_model.weights.type
    gal_path = (
        None
        if params_model.gal_text
        else resolve_gal_path(container, dataset_id, req.geo_level, weights_type)
    )
    gal_path_str = str(gal_path) if gal_path is not None else None

    ctx = AnalysisContext(
        release_id=container.settings.geoquipu_data_release,
        catalog_version=container.catalog.catalog_version,
        dataset_id=dataset_id,
        metric_id=metric_id,
        metric_version=metric_version,
        geo_level=req.geo_level.value,
        territory_scope=req.parent_geo_id or "pais:PER",
        source_table=source_table,
        citation=citation,
        min_cell=container.settings.geoquipu_min_cell,
        weights_spec=params_model.weights.model_dump(mode="json"),
    )
    cache_key = build_analysis_cache_key(
        release_id=ctx.release_id,
        operation=req.operation,
        params={**params_model.model_dump(mode="json"), "n_rows": len(rows)},
        dataset_id=ctx.dataset_id,
        geo_level=ctx.geo_level,
        territory_scope=ctx.territory_scope,
        metric_id=ctx.metric_id,
    )
    cost = estimate_spatial_cost(req.operation, len(rows))
    return (
        rows,
        params_model.model_dump(mode="json"),
        ctx.model_dump(mode="json"),
        gal_path_str,
        cache_key,
        cost,
    )


def queue_analysis_job(
    container: AppContainer,
    *,
    kind: str,
    operation: str,
    rows: list[dict[str, Any]],
    params_dict: dict[str, Any],
    context_dict: dict[str, Any],
    gal_path_str: str | None,
    cache_key: str,
    cost: OperationCostEstimate,
) -> JobQueuedResponse:
    job_id = uuid4().hex
    now = datetime.now(UTC).isoformat()
    initial = JobStatusResponse(
        job_id=job_id,
        status="queued",
        progress=0,
        operation=operation,
        result=None,
        error=None,
        created_at=now,
        updated_at=now,
    )
    container.state_backend.set_json(
        job_storage_key(job_id),
        initial.model_dump(mode="json"),
        ttl_seconds=86_400,
    )
    execute_stub_immediately = (
        not container.api_settings.api_enable_valkey
    ) or isinstance(get_broker(), StubBroker)
    from geoquipu_api.jobs.actors import dispatch_analysis_job

    dispatch_analysis_job(
        container.state_backend,
        job_id=job_id,
        kind=kind,
        operation=operation,
        rows=rows,
        params_dict=params_dict,
        context_dict=context_dict,
        gal_path_str=gal_path_str,
        cache_key=cache_key,
        cache_ttl_seconds=container.api_settings.api_cache_ttl_seconds,
        execute_stub_immediately=execute_stub_immediately,
    )
    return JobQueuedResponse(
        job_id=job_id,
        status="queued",
        operation=operation,
        cost_estimate=cost,
    )


def classic_hot_key(container: AppContainer, req: ClassicStatsRequest) -> str | None:
    if req.rows is not None:
        return None
    params_norm = json.dumps(req.params, sort_keys=True, ensure_ascii=False, default=str)
    return (
        f"classic:{id(container.state_backend)}:{container.settings.geoquipu_data_release}:"
        f"{req.operation}:{req.dataset_id or 'censo_2017'}:{req.metric_id or ''}:"
        f"{req.agg_ratio or ''}:{req.geo_level.value}:{req.parent_geo_id or ''}:{params_norm}"
    )


def get_job_status(container: AppContainer, job_id: str) -> JobStatusResponse:
    """Obtiene el estado y resultado de un job Dramatiq desde Valkey/memoria."""
    raw = container.state_backend.get_json(job_storage_key(job_id))
    if raw is None:
        raise AnalysisPreconditionFailedError(f"Trabajo `{job_id}` no encontrado o expirado.")
    return JobStatusResponse.model_validate(raw)
