"""Actores Dramatiq para ejecutar trabajos estadísticos o espaciales asíncronos."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import dramatiq

from geoquipu_api.deps import StateBackend
from geoquipu_api.jobs.broker import build_job_state_backend, get_broker, job_storage_key
from geoquipu_api.services.analysis_runners import (
    execute_classic_worker,
    execute_spatial_worker,
)
from geoquipu_api.telemetry import get_logger

_BROKER = get_broker()


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def run_analysis_job_with_backend(
    state_backend: StateBackend,
    *,
    job_id: str,
    kind: str,
    operation: str,
    rows: list[dict[str, Any]],
    params_dict: dict[str, Any],
    context_dict: dict[str, Any],
    gal_path_str: str | None = None,
    cache_key: str | None = None,
    cache_ttl_seconds: int = 3600,
) -> dict[str, Any]:
    """Ejecuta un análisis en segundo plano y actualiza su estado en `state_backend`."""
    key = job_storage_key(job_id)
    existing = state_backend.get_json(key) or {}
    created_at = str(existing.get("created_at") or _utc_now_iso())

    state_backend.set_json(
        key,
        {
            "job_id": job_id,
            "status": "running",
            "progress": 25,
            "operation": operation,
            "result": None,
            "error": None,
            "created_at": created_at,
            "updated_at": _utc_now_iso(),
        },
        ttl_seconds=86_400,
    )

    try:
        if kind == "classic":
            result = execute_classic_worker(operation, rows, params_dict, context_dict)
        elif kind == "spatial":
            result = execute_spatial_worker(
                operation,
                rows,
                params_dict,
                context_dict,
                gal_path_str=gal_path_str,
            )
        else:
            raise ValueError(f"Tipo de análisis desconocido en job: `{kind}`.")

        if cache_key:
            state_backend.set_json(cache_key, result, ttl_seconds=cache_ttl_seconds)

        done_payload = {
            "job_id": job_id,
            "status": "done",
            "progress": 100,
            "operation": operation,
            "result": result,
            "error": None,
            "created_at": created_at,
            "updated_at": _utc_now_iso(),
        }
        state_backend.set_json(key, done_payload, ttl_seconds=86_400)
        return done_payload
    except Exception as exc:
        get_logger().exception("analysis_job_failed", job_id=job_id, error=str(exc))
        failed_payload = {
            "job_id": job_id,
            "status": "failed",
            "progress": 100,
            "operation": operation,
            "result": None,
            "error": str(exc),
            "created_at": created_at,
            "updated_at": _utc_now_iso(),
        }
        state_backend.set_json(key, failed_payload, ttl_seconds=86_400)
        return failed_payload


@dramatiq.actor(broker=_BROKER, actor_name="run_analysis_job", max_retries=0)
def run_analysis_job(
    job_id: str,
    kind: str,
    operation: str,
    rows: list[dict[str, Any]],
    params_dict: dict[str, Any],
    context_dict: dict[str, Any],
    gal_path_str: str | None = None,
    cache_key: str | None = None,
    cache_ttl_seconds: int = 3600,
) -> dict[str, Any]:
    """Actor Dramatiq ejecutado por el worker o StubWorker."""
    backend = build_job_state_backend()
    try:
        return run_analysis_job_with_backend(
            backend,
            job_id=job_id,
            kind=kind,
            operation=operation,
            rows=rows,
            params_dict=params_dict,
            context_dict=context_dict,
            gal_path_str=gal_path_str,
            cache_key=cache_key,
            cache_ttl_seconds=cache_ttl_seconds,
        )
    finally:
        backend.close()


def dispatch_analysis_job(
    state_backend: StateBackend,
    *,
    job_id: str,
    kind: str,
    operation: str,
    rows: list[dict[str, Any]],
    params_dict: dict[str, Any],
    context_dict: dict[str, Any],
    gal_path_str: str | None = None,
    cache_key: str | None = None,
    cache_ttl_seconds: int = 3600,
    execute_stub_immediately: bool = False,
) -> None:
    """Encola el job en Dramatiq (o lo ejecuta en proceso cuando no hay worker/Valkey)."""
    if execute_stub_immediately:
        run_analysis_job_with_backend(
            state_backend,
            job_id=job_id,
            kind=kind,
            operation=operation,
            rows=rows,
            params_dict=params_dict,
            context_dict=context_dict,
            gal_path_str=gal_path_str,
            cache_key=cache_key,
            cache_ttl_seconds=cache_ttl_seconds,
        )
        return
    run_analysis_job.send(
        job_id,
        kind,
        operation,
        rows,
        params_dict,
        context_dict,
        gal_path_str,
        cache_key,
        cache_ttl_seconds,
    )
