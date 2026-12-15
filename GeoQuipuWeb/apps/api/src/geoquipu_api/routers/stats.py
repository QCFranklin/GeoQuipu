"""Routers de análisis estadístico clásico y espacial [SPEC-03 §2]."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse

from geoquipu_api.arrow_codec import negotiate_analytical_response
from geoquipu_api.deps import AppContainer, get_container
from geoquipu_api.services import (
    run_classic_analysis_async,
    run_spatial_analysis_async,
)
from geoquipu_api.services.contracts import (
    ClassicStatsRequest,
    JobQueuedResponse,
    SpatialStatsRequest,
)

router = APIRouter(prefix="/stats", tags=["Estadística"])


@router.post(
    "/classic",
    responses={202: {"model": JobQueuedResponse}},
)
async def classic_stats_endpoint(
    payload: ClassicStatsRequest,
    request: Request,
    container: Annotated[AppContainer, Depends(get_container)],
) -> Response:
    """Ejecuta `wilson_ci` o `empirical_bayes` (Arrow IPC/JSON o HTTP 202 en jobs)."""
    result = await run_classic_analysis_async(container, payload)
    if isinstance(result, JobQueuedResponse):
        return JSONResponse(status_code=202, content=result.model_dump(mode="json"))

    envelope = {
        "summary": result.get("summary"),
        "warnings": result.get("warnings", []),
        "provenance": result.get("provenance"),
        "cache_key": result.get("cache_key"),
        "cost_estimate": result.get("cost_estimate"),
    }
    return negotiate_analytical_response(
        request,
        rows=result.get("values", []),
        json_payload=result,
        envelope_metadata=envelope,
    )


@router.post(
    "/spatial",
    responses={202: {"model": JobQueuedResponse}},
)
async def spatial_stats_endpoint(
    payload: SpatialStatsRequest,
    request: Request,
    container: Annotated[AppContainer, Depends(get_container)],
) -> Response:
    """Ejecuta `moran_global` o `lisa_local` con FDR e islas (Arrow IPC/JSON o HTTP 202)."""
    result = await run_spatial_analysis_async(container, payload)
    if isinstance(result, JobQueuedResponse):
        return JSONResponse(status_code=202, content=result.model_dump(mode="json"))

    envelope = {
        "summary": result.get("summary"),
        "warnings": result.get("warnings", []),
        "provenance": result.get("provenance"),
        "cache_key": result.get("cache_key"),
        "cost_estimate": result.get("cost_estimate"),
    }
    return negotiate_analytical_response(
        request,
        rows=result.get("values", []),
        json_payload=result,
        envelope_metadata=envelope,
    )
