"""Router de estado y salud del servicio (`GET /api/v1/health`) [SPEC-03 §2]."""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse

from geoquipu_api.deps import AppContainer, ValkeyStateBackend, get_container
from geoquipu_api.services.contracts import HealthResponse
from geoquipu_api.telemetry import render_prometheus_metrics

router = APIRouter(tags=["Salud"])


def _probe_clickhouse(container: AppContainer) -> bool:
    if container.clickhouse_client is None:
        return False
    try:
        container.clickhouse_client.query("SELECT 1")
        return True
    except Exception:
        return False


def _probe_valkey(container: AppContainer) -> bool:
    if not isinstance(container.state_backend, ValkeyStateBackend):
        return False
    try:
        return bool(container.state_backend._client.ping())
    except Exception:
        return False


@router.get("/health", response_model=HealthResponse)
async def health_check(
    container: Annotated[AppContainer, Depends(get_container)],
) -> HealthResponse:
    """Verifica conectividad básica con ClickHouse, Valkey y release activo."""
    ch_ok, valkey_ok = await asyncio.gather(
        asyncio.to_thread(_probe_clickhouse, container),
        asyncio.to_thread(_probe_valkey, container),
    )

    status = (
        "ok"
        if (
            (ch_ok or not container.api_settings.api_enable_clickhouse)
            and (valkey_ok or not container.api_settings.api_enable_valkey)
        )
        else "degraded"
    )
    return HealthResponse(
        status=status,
        release_id=container.settings.geoquipu_data_release,
        catalog_version=container.catalog.catalog_version,
        clickhouse_ok=ch_ok,
        valkey_ok=valkey_ok,
    )


@router.get("/metrics", include_in_schema=False)
async def prometheus_metrics() -> PlainTextResponse:
    """Expone métricas operativas en formato OpenMetrics/Prometheus [OPS-02 §1.1]."""
    return PlainTextResponse(
        render_prometheus_metrics(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )
