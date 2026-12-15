"""Routers REST de apoyo a decisiones (ranking, benchmark y ficha combinada) [SPEC-03]."""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends

from geoquipu_api.deps import AppContainer, get_container
from geoquipu_api.services import (
    benchmark_territory,
    build_decision_brief,
    rank_territories,
)
from geoquipu_api.services.contracts import (
    DecisionBriefRequest,
    DecisionBriefResponse,
    TerritoryBenchmarkRequest,
    TerritoryBenchmarkResponse,
    TerritoryRankRequest,
    TerritoryRankResponse,
)

router = APIRouter(prefix="/decision", tags=["Decisiones"])


@router.post("/rank", response_model=TerritoryRankResponse)
async def rank_territories_endpoint(
    payload: TerritoryRankRequest,
    container: Annotated[AppContainer, Depends(get_container)],
) -> TerritoryRankResponse:
    """Ordena territorios por prioridad o desempeño excluyendo unidades inestables."""
    return await asyncio.to_thread(rank_territories, container, payload)


@router.post("/benchmark", response_model=TerritoryBenchmarkResponse)
async def benchmark_territory_endpoint(
    payload: TerritoryBenchmarkRequest,
    container: Annotated[AppContainer, Depends(get_container)],
) -> TerritoryBenchmarkResponse:
    """Contrasta un territorio frente a su provincia, departamento y promedio nacional."""
    return await asyncio.to_thread(benchmark_territory, container, payload)


@router.post("/brief", response_model=DecisionBriefResponse)
async def decision_brief_endpoint(
    payload: DecisionBriefRequest,
    container: Annotated[AppContainer, Depends(get_container)],
) -> DecisionBriefResponse:
    """Construye una ficha combinada Censo + ENAHO separando universos."""
    return await asyncio.to_thread(build_decision_brief, container, payload)
