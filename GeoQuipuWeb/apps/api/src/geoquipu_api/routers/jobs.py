"""Router de estado y resultados de trabajos Dramatiq (`GET /api/v1/jobs/{job_id}`)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from geoquipu_api.deps import AppContainer, get_container
from geoquipu_api.services import get_job_status
from geoquipu_api.services.contracts import JobStatusResponse

router = APIRouter(prefix="/jobs", tags=["Trabajos"])


@router.get("/{job_id}", response_model=JobStatusResponse)
def job_status_endpoint(
    job_id: str,
    container: Annotated[AppContainer, Depends(get_container)],
) -> JobStatusResponse:
    """Consulta el progreso y resultado serializado de un trabajo asíncrono."""
    return get_job_status(container, job_id)
