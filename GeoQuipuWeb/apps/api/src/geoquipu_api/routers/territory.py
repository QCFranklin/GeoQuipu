"""Routers de búsqueda, desambiguación y ficha territorial [SPEC-03 §2]."""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from geoquipu_api.deps import AppContainer, get_container
from geoquipu_api.services import (
    get_territory_profile,
    resolve_territory,
    try_get_cached_territory_profile,
)
from geoquipu_api.services.contracts import TerritoryProfile, TerritoryResolveResponse

router = APIRouter(prefix="/territory", tags=["Territorio"])


@router.get("/resolve", response_model=TerritoryResolveResponse)
async def resolve_territory_endpoint(
    container: Annotated[AppContainer, Depends(get_container)],
    q: str = Query(..., min_length=1, description="Nombre territorial o UBIGEO INEI"),
    dataset_id: str = Query(default="censo_2017"),
    geo_level: str | None = Query(default=None),
    limit: int = Query(default=10, ge=1, le=50),
) -> TerritoryResolveResponse:
    """Resuelve referencias territoriales con ranking difuso y detección de homónimos."""
    return resolve_territory(
        container,
        query=q,
        dataset_id=dataset_id,
        geo_level=geo_level,
        limit=limit,
        raise_on_ambiguous=False,
    )


@router.get("/{geo_id:path}", response_model=TerritoryProfile)
async def territory_profile_endpoint(
    geo_id: str,
    container: Annotated[AppContainer, Depends(get_container)],
    dataset_id: str = Query(default="censo_2017"),
) -> TerritoryProfile:
    """Devuelve la ficha oficial de un territorio (`pais:`, `dpto:`, `prov:`, `dist:`, `harm:`)."""
    cached = try_get_cached_territory_profile(container, geo_id=geo_id, dataset_id=dataset_id)
    if cached is not None:
        return cached
    return await asyncio.to_thread(
        get_territory_profile,
        container,
        geo_id=geo_id,
        dataset_id=dataset_id,
    )
