"""Routers de consulta certificada e intercensal (`Arrow IPC` por defecto) [SPEC-03 §2]."""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response

from geoquipu_api.arrow_codec import (
    ARROW_STREAM_MEDIA_TYPE,
    negotiate_analytical_response,
    wants_json,
)
from geoquipu_api.deps import AppContainer, get_container
from geoquipu_api.services import (
    compare_intercensal,
    query_indicator_http_payload,
    try_get_cached_indicator_http_payload,
)
from geoquipu_api.services.contracts import (
    IndicatorQueryRequest,
    IndicatorQueryResponse,
    IntercensalQueryRequest,
    IntercensalQueryResponse,
)

router = APIRouter(prefix="/query", tags=["Consultas"])


@router.post("/indicator", response_model=IndicatorQueryResponse)
async def query_indicator_endpoint(
    payload: IndicatorQueryRequest,
    request: Request,
    container: Annotated[AppContainer, Depends(get_container)],
) -> Response:
    """Ejecuta una métrica certificada sobre un operativo único (Arrow IPC o JSON)."""
    accept_json = wants_json(request)
    cached = try_get_cached_indicator_http_payload(
        container,
        payload,
        accept_json=accept_json,
    )
    if cached is not None:
        raw_bytes, media_type = cached
    else:
        raw_bytes, media_type = await asyncio.to_thread(
            query_indicator_http_payload,
            container,
            payload,
            accept_json=accept_json,
        )
    headers = (
        {"X-GeoQuipu-Format": "arrow-stream"} if media_type == ARROW_STREAM_MEDIA_TYPE else None
    )
    return Response(
        content=raw_bytes,
        status_code=200,
        media_type=media_type,
        headers=headers,
    )


@router.post("/intercensal", response_model=IntercensalQueryResponse)
async def query_intercensal_endpoint(
    payload: IntercensalQueryRequest,
    request: Request,
    container: Annotated[AppContainer, Depends(get_container)],
) -> Response:
    """Ejecuta comparación intercensal armonizada bloqueando métricas `no_comparable`."""
    result = await asyncio.to_thread(compare_intercensal, container, payload)
    envelope = {
        "crosswalk_id": result.crosswalk_id,
        "metric_id": result.metric_id,
        "dataset_a": result.dataset_a,
        "dataset_b": result.dataset_b,
        "mode": result.mode.value,
        "comparability": result.comparability.value,
        "years_elapsed": result.years_elapsed,
        "summary": result.summary.model_dump(mode="json"),
        "provenance": result.provenance.model_dump(mode="json"),
    }
    return negotiate_analytical_response(
        request,
        rows=result.rows,
        json_payload=result,
        envelope_metadata=envelope,
    )
