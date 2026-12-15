"""Servicio de análisis estadístico clásico/espacial, caché Valkey y jobs [SPEC-03, ARCH-04]."""

from __future__ import annotations

import asyncio
from typing import Any

from geoquipu_api.deps import AppContainer
from geoquipu_api.services.analysis_inputs import (
    classic_hot_key,
    get_job_status,
    prepare_classic_inputs,
    prepare_spatial_inputs,
    queue_analysis_job,
)
from geoquipu_api.services.analysis_runners import (
    execute_classic_worker,
    execute_spatial_worker,
)
from geoquipu_api.services.contracts import (
    ClassicStatsRequest,
    JobQueuedResponse,
    SpatialStatsRequest,
)
from geoquipu_api.telemetry import record_cache_event
from geoquipu_stats_classic import estimate_classic_cost


def _check_hot_classic_cache(container: AppContainer, hot_key: str | None) -> dict[str, Any] | None:
    if hot_key is None:
        return None
    hot_hit = container.hot_cache.get(hot_key)
    if isinstance(hot_hit, dict):
        record_cache_event("hit")
        return hot_hit
    return None


def _store_classic_caches(
    container: AppContainer,
    *,
    cache_key: str,
    hot_key: str | None,
    result: dict[str, Any],
) -> None:
    ttl = container.api_settings.api_cache_ttl_seconds
    container.state_backend.set_json(cache_key, result, ttl_seconds=ttl)
    if hot_key is not None:
        container.hot_cache.set(hot_key, result, ttl_seconds=ttl)


async def run_classic_analysis_async(
    container: AppContainer,
    req: ClassicStatsRequest,
) -> dict[str, Any] | JobQueuedResponse:
    """Ejecuta análisis clásico (`wilson_ci` / `empirical_bayes`) en caché, ProcessPool o job."""
    hot_key = classic_hot_key(container, req)
    if (hit := _check_hot_classic_cache(container, hot_key)) is not None:
        return hit

    rows, params_dict, context_dict, cache_key = await asyncio.to_thread(
        prepare_classic_inputs, container, req
    )
    cached = await asyncio.to_thread(container.state_backend.get_json, cache_key)
    if cached is not None:
        record_cache_event("hit")
        if hot_key is not None:
            container.hot_cache.set(
                hot_key, cached, ttl_seconds=container.api_settings.api_cache_ttl_seconds
            )
        return cached
    record_cache_event("miss")

    cost = estimate_classic_cost(req.operation, len(rows))
    if cost.mode == "job":
        return queue_analysis_job(
            container,
            kind="classic",
            operation=req.operation,
            rows=rows,
            params_dict=params_dict,
            context_dict=context_dict,
            gal_path_str=None,
            cache_key=cache_key,
            cost=cost,
        )

    loop = asyncio.get_running_loop()
    result = await loop.run_in_executor(
        container.process_pool,
        execute_classic_worker,
        req.operation,
        rows,
        params_dict,
        context_dict,
    )
    _store_classic_caches(container, cache_key=cache_key, hot_key=hot_key, result=result)
    return result


def run_classic_analysis_sync(
    container: AppContainer,
    req: ClassicStatsRequest,
) -> dict[str, Any] | JobQueuedResponse:
    """Versión síncrona para pruebas directas o contextos sin event loop."""
    hot_key = classic_hot_key(container, req)
    if (hit := _check_hot_classic_cache(container, hot_key)) is not None:
        return hit

    rows, params_dict, context_dict, cache_key = prepare_classic_inputs(container, req)
    cached = container.state_backend.get_json(cache_key)
    if cached is not None:
        record_cache_event("hit")
        if hot_key is not None:
            container.hot_cache.set(
                hot_key, cached, ttl_seconds=container.api_settings.api_cache_ttl_seconds
            )
        return cached
    record_cache_event("miss")

    cost = estimate_classic_cost(req.operation, len(rows))
    if cost.mode == "job":
        return queue_analysis_job(
            container,
            kind="classic",
            operation=req.operation,
            rows=rows,
            params_dict=params_dict,
            context_dict=context_dict,
            gal_path_str=None,
            cache_key=cache_key,
            cost=cost,
        )

    result = execute_classic_worker(req.operation, rows, params_dict, context_dict)
    _store_classic_caches(container, cache_key=cache_key, hot_key=hot_key, result=result)
    return result


async def run_spatial_analysis_async(
    container: AppContainer,
    req: SpatialStatsRequest,
) -> dict[str, Any] | JobQueuedResponse:
    """Ejecuta `moran_global` o `lisa_local` en caché, ProcessPool o cola Dramatiq."""
    rows, params_dict, context_dict, gal_path_str, cache_key, cost = await asyncio.to_thread(
        prepare_spatial_inputs, container, req
    )
    if not req.force_job:
        cached = await asyncio.to_thread(container.state_backend.get_json, cache_key)
        if cached is not None:
            record_cache_event("hit")
            return cached
        record_cache_event("miss")

    if req.force_job or cost.mode == "job":
        return queue_analysis_job(
            container,
            kind="spatial",
            operation=req.operation,
            rows=rows,
            params_dict=params_dict,
            context_dict=context_dict,
            gal_path_str=gal_path_str,
            cache_key=cache_key,
            cost=cost,
        )

    loop = asyncio.get_running_loop()
    result = await loop.run_in_executor(
        container.process_pool,
        execute_spatial_worker,
        req.operation,
        rows,
        params_dict,
        context_dict,
        gal_path_str,
    )
    container.state_backend.set_json(
        cache_key,
        result,
        ttl_seconds=container.api_settings.api_cache_ttl_seconds,
    )
    return result


def run_spatial_analysis_sync(
    container: AppContainer,
    req: SpatialStatsRequest,
) -> dict[str, Any] | JobQueuedResponse:
    """Versión síncrona para pruebas directas o contextos sin event loop."""
    rows, params_dict, context_dict, gal_path_str, cache_key, cost = prepare_spatial_inputs(
        container, req
    )
    if not req.force_job:
        cached = container.state_backend.get_json(cache_key)
        if cached is not None:
            record_cache_event("hit")
            return cached
        record_cache_event("miss")

    if req.force_job or cost.mode == "job":
        return queue_analysis_job(
            container,
            kind="spatial",
            operation=req.operation,
            rows=rows,
            params_dict=params_dict,
            context_dict=context_dict,
            gal_path_str=gal_path_str,
            cache_key=cache_key,
            cost=cost,
        )

    result = execute_spatial_worker(
        req.operation,
        rows,
        params_dict,
        context_dict,
        gal_path_str=gal_path_str,
    )
    container.state_backend.set_json(
        cache_key,
        result,
        ttl_seconds=container.api_settings.api_cache_ttl_seconds,
    )
    return result


__all__ = [
    "get_job_status",
    "run_classic_analysis_async",
    "run_classic_analysis_sync",
    "run_spatial_analysis_async",
    "run_spatial_analysis_sync",
]
