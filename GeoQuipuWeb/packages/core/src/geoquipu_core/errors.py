"""Modelos de errores de dominio y formato RFC 9457 (Problem Details)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ErrorCode(StrEnum):
    """Códigos canónicos de error en la API de GeoQuipu (SPEC-03 §2.2)."""

    DATASET_NOT_FOUND = "DATASET_NOT_FOUND"
    METRIC_NOT_FOUND = "METRIC_NOT_FOUND"
    METRIC_NOT_AVAILABLE = "METRIC_NOT_AVAILABLE"
    TERRITORY_AMBIGUOUS = "TERRITORY_AMBIGUOUS"
    METRIC_NOT_COMPARABLE = "METRIC_NOT_COMPARABLE"
    CROSSWALK_NOT_AVAILABLE = "CROSSWALK_NOT_AVAILABLE"
    ANALYSIS_PRECONDITION_FAILED = "ANALYSIS_PRECONDITION_FAILED"
    ANALYSIS_TOO_LARGE = "ANALYSIS_TOO_LARGE"
    RATE_LIMITED = "RATE_LIMITED"


_ERROR_TITLES: dict[ErrorCode, str] = {
    ErrorCode.DATASET_NOT_FOUND: "Operativo estadístico no encontrado",
    ErrorCode.METRIC_NOT_FOUND: "Métrica no encontrada en el catálogo",
    ErrorCode.METRIC_NOT_AVAILABLE: "Métrica no disponible para el nivel o operativo solicitado",
    ErrorCode.TERRITORY_AMBIGUOUS: "Referencia territorial ambigua",
    ErrorCode.METRIC_NOT_COMPARABLE: "Métrica no comparable entre los operativos solicitados",
    ErrorCode.CROSSWALK_NOT_AVAILABLE: "Puente territorial (crosswalk) no disponible",
    ErrorCode.ANALYSIS_PRECONDITION_FAILED: "Precondición estadística o espacial no cumplida",
    ErrorCode.ANALYSIS_TOO_LARGE: "Análisis excede el límite máximo permitido",
    ErrorCode.RATE_LIMITED: "Límite de solicitudes excedido",
}


class ProblemDetail(BaseModel):
    """Representación RFC 9457 de errores de GeoQuipu."""

    model_config = ConfigDict(extra="forbid")

    type: str
    title: str
    status: int = Field(ge=400, le=599)
    detail: str
    code: ErrorCode
    instance: str | None = None
    extensions: dict[str, Any] = Field(default_factory=dict)


class GeoQuipuError(Exception):
    """Excepción base de dominio traducible a RFC 9457."""

    code: ErrorCode
    status_code: int
    title: str

    def __init__(
        self,
        detail: str,
        *,
        extensions: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(detail)
        self.detail = detail
        self.extensions = dict(extensions or {})

    def to_problem_detail(self, instance: str | None = None) -> ProblemDetail:
        """Convierte la excepción a un modelo RFC 9457 ProblemDetail."""
        slug = self.code.value.lower().replace("_", "-")
        return ProblemDetail(
            type=f"https://geoquipu.pe/errors/{slug}",
            title=getattr(self, "title", _ERROR_TITLES[self.code]),
            status=self.status_code,
            detail=self.detail,
            code=self.code,
            instance=instance,
            extensions=self.extensions,
        )


class DatasetNotFoundError(GeoQuipuError):
    code = ErrorCode.DATASET_NOT_FOUND
    status_code = 404
    title = _ERROR_TITLES[ErrorCode.DATASET_NOT_FOUND]


class MetricNotFoundError(GeoQuipuError):
    code = ErrorCode.METRIC_NOT_FOUND
    status_code = 404
    title = _ERROR_TITLES[ErrorCode.METRIC_NOT_FOUND]


class MetricNotAvailableError(GeoQuipuError):
    code = ErrorCode.METRIC_NOT_AVAILABLE
    status_code = 422
    title = _ERROR_TITLES[ErrorCode.METRIC_NOT_AVAILABLE]


class TerritoryAmbiguousError(GeoQuipuError):
    code = ErrorCode.TERRITORY_AMBIGUOUS
    status_code = 409
    title = _ERROR_TITLES[ErrorCode.TERRITORY_AMBIGUOUS]


class MetricNotComparableError(GeoQuipuError):
    code = ErrorCode.METRIC_NOT_COMPARABLE
    status_code = 422
    title = _ERROR_TITLES[ErrorCode.METRIC_NOT_COMPARABLE]


class CrosswalkNotAvailableError(GeoQuipuError):
    code = ErrorCode.CROSSWALK_NOT_AVAILABLE
    status_code = 422
    title = _ERROR_TITLES[ErrorCode.CROSSWALK_NOT_AVAILABLE]


class AnalysisPreconditionFailedError(GeoQuipuError):
    code = ErrorCode.ANALYSIS_PRECONDITION_FAILED
    status_code = 422
    title = _ERROR_TITLES[ErrorCode.ANALYSIS_PRECONDITION_FAILED]


class AnalysisTooLargeError(GeoQuipuError):
    code = ErrorCode.ANALYSIS_TOO_LARGE
    status_code = 413
    title = _ERROR_TITLES[ErrorCode.ANALYSIS_TOO_LARGE]


class RateLimitedError(GeoQuipuError):
    code = ErrorCode.RATE_LIMITED
    status_code = 429
    title = _ERROR_TITLES[ErrorCode.RATE_LIMITED]
