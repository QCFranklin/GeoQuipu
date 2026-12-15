"""Routers del catálogo semántico y notas metodológicas [SPEC-03 §2]."""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from geoquipu_api.deps import AppContainer, get_container
from geoquipu_api.services import (
    get_methodology_note,
    get_metric_detail,
    list_datasets,
    list_metrics,
)
from geoquipu_api.services.contracts import (
    DatasetInfo,
    MethodologyNoteResponse,
    MetricDetail,
    MetricSummaryItem,
)

router = APIRouter(prefix="/catalog", tags=["Catálogo"])


@router.get("/datasets", response_model=list[DatasetInfo])
async def get_datasets(
    container: Annotated[AppContainer, Depends(get_container)],
) -> list[DatasetInfo]:
    """Lista los operativos censales/encuestas registrados en el catálogo semántico."""
    return list_datasets(container)


@router.get("/metrics", response_model=list[MetricSummaryItem])
async def get_metrics(
    container: Annotated[AppContainer, Depends(get_container)],
    dataset_id: str | None = Query(default=None),
    dominio: str | None = Query(default=None),
    comparable_con: str | None = Query(default=None),
) -> list[MetricSummaryItem]:
    """Lista métricas certificadas filtrables por operativo, dominio o comparabilidad."""
    return list_metrics(
        container,
        dataset_id=dataset_id,
        dominio=dominio,
        comparable_con=comparable_con,
    )


@router.get("/metrics/{metric_id}", response_model=MetricDetail)
async def get_metric_by_id(
    metric_id: str,
    container: Annotated[AppContainer, Depends(get_container)],
) -> MetricDetail:
    """Devuelve la ficha metodológica completa de una métrica."""
    return get_metric_detail(container, metric_id)


@router.get("/methodology", response_model=MethodologyNoteResponse)
async def get_methodology(
    container: Annotated[AppContainer, Depends(get_container)],
    metric_id: str | None = Query(default=None),
    nota_id: str | None = Query(default=None),
) -> MethodologyNoteResponse:
    """Devuelve notas metodológicas oficiales y reglas de comparabilidad."""
    return await asyncio.to_thread(
        get_methodology_note,
        container,
        metric_id=metric_id,
        nota_id=nota_id,
    )
