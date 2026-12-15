"""Traductor determinista de banderas estadísticas y cautelas a lenguaje ciudadano [SPEC-03]."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from geoquipu_core import ComparabilityLevel, QualityFlag

TrustLevel = Literal["alta", "media", "precaucion"]


class PlainTrustSummary(BaseModel):
    """Resumen de confianza y advertencias sin jerga estadística para usuarios no expertos."""

    model_config = ConfigDict(extra="forbid")

    trust_level: TrustLevel
    badge_label: str
    plain_warnings: list[str] = Field(default_factory=list)


def format_plain_metric_value(value: float | None, unit: str) -> str:
    """Formatea un valor numérico con su unidad legible en español peruano."""
    if value is None:
        return "N/D"
    if unit == "percent":
        return f"{value:.1f}%"
    if unit == "pp":
        sign = "+" if value > 0 else ""
        return f"{sign}{value:.1f} p.p."
    if unit == "monetary_pen":
        return f"S/ {value:,.2f}"
    if unit in {"count", "persons", "households"}:
        return f"{round(value):,}"
    return f"{value:.2f}"


def translate_quality_flags(
    flags: Sequence[QualityFlag],
    *,
    dataset_kind: str = "censo",
    level_adjusted: bool = False,
    comparability: ComparabilityLevel | None = None,
    extra_warnings: Sequence[str] = (),
) -> PlainTrustSummary:
    """Convierte `QualityFlag` y estado de encuesta/crosswalk en cautelas legibles."""
    flag_set = set(flags)
    warnings: list[str] = []

    if QualityFlag.SUPPRESSED in flag_set:
        warnings.append(
            "Dato ocultado por secreto estadístico: hay muy pocos casos en esta zona."
        )
    if QualityFlag.CV_NO_CONFIABLE in flag_set:
        warnings.append(
            "Muestra insuficiente en esta encuesta (margen de error muy alto); "
            "tómalo solo como referencia y evita usarlo para decisiones puntuales."
        )
    elif QualityFlag.CV_REFERENCIAL in flag_set:
        warnings.append(
            "Estimación de encuesta con margen de error moderado; conviene contrastarla con "
            "otra fuente antes de decidir."
        )
    if QualityFlag.LOW_RELIABILITY in flag_set:
        warnings.append(
            "Hay pocos casos registrados en este territorio; tómalo como un valor aproximado."
        )
    if level_adjusted:
        warnings.append(
            "La encuesta ENAHO mide este tema por departamento y no por distrito, "
            "por lo que se muestra el dato del departamento."
        )
    if comparability == ComparabilityLevel.NO_COMPARABLE or QualityFlag.NO_COMPARABLE in flag_set:
        warnings.append(
            "No se puede comparar 2017 y 2025 porque cambió la pregunta o metodología del censo."
        )
    elif comparability == ComparabilityLevel.HOMOLOGADA or QualityFlag.HOMOLOGADA in flag_set:
        warnings.append(
            "Comparación 2017 ↔ 2025 homologada: hubo ajustes menores entre cuestionarios."
        )

    for w in extra_warnings:
        cleaned = w.strip()
        if cleaned and cleaned not in warnings:
            warnings.append(cleaned)

    if (
        QualityFlag.SUPPRESSED in flag_set
        or QualityFlag.CV_NO_CONFIABLE in flag_set
        or QualityFlag.NO_COMPARABLE in flag_set
        or comparability == ComparabilityLevel.NO_COMPARABLE
    ):
        return PlainTrustSummary(
            trust_level="precaucion",
            badge_label="Precaución: dato no comparable o muestra muy pequeña",
            plain_warnings=warnings,
        )

    if (
        QualityFlag.LOW_RELIABILITY in flag_set
        or QualityFlag.CV_REFERENCIAL in flag_set
        or level_adjusted
        or comparability == ComparabilityLevel.HOMOLOGADA
    ):
        return PlainTrustSummary(
            trust_level="media",
            badge_label=(
                "Encuesta ENAHO (nivel departamental)"
                if dataset_kind == "encuesta"
                else "Dato oficial con cautela de lectura"
            ),
            plain_warnings=warnings,
        )

    if dataset_kind == "encuesta":
        return PlainTrustSummary(
            trust_level="alta",
            badge_label="Encuesta ENAHO confiable (nivel nacional/departamental)",
            plain_warnings=warnings,
        )

    return PlainTrustSummary(
        trust_level="alta",
        badge_label="Dato censal oficial completo",
        plain_warnings=warnings,
    )
