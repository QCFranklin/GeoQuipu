"""Estimación de costo computacional para estadística espacial [SPEC-04 §3, ARCH-03 §2]."""

from __future__ import annotations

from geoquipu_core import (
    AnalysisPreconditionFailedError,
    AnalysisTooLargeError,
    OperationCostEstimate,
)

# Límites definidos en SPEC-04 §3: (max_sync_units, max_job_units)
_SPATIAL_LIMITS: dict[str, tuple[int, int]] = {
    "moran_global": (5_000, 250_000),
    "lisa_local": (5_000, 250_000),
    "getis_ord_gi_star": (5_000, 250_000),
    "h3_aggregation": (50_000, 2_000_000),
    "regionalization_skater": (2_000, 20_000),
    "regionalization_max_p": (2_000, 20_000),
    "spatial_regression_ols": (10_000, 100_000),
    "spatial_regression_lag_error": (10_000, 100_000),
    "gwr": (1_500, 10_000),
}

_SECONDS_PER_UNIT: dict[str, float] = {
    "moran_global": 4.0e-4,
    "lisa_local": 6.0e-4,
    "getis_ord_gi_star": 5.0e-4,
    "h3_aggregation": 5.0e-5,
    "regionalization_skater": 2.5e-3,
    "regionalization_max_p": 3.5e-3,
    "spatial_regression_ols": 3.0e-4,
    "spatial_regression_lag_error": 8.0e-4,
    "gwr": 6.0e-3,
}


def estimate_spatial_cost(operation: str, n_units: int) -> OperationCostEstimate:
    """Estima tiempo, memoria y modo síncrono/job para análisis espacial [SPEC-04 §3]."""
    if n_units < 0:
        raise AnalysisPreconditionFailedError("El número de unidades debe ser no negativo.")
    if operation not in _SPATIAL_LIMITS:
        raise AnalysisPreconditionFailedError(
            f"Operación de estadística espacial no reconocida: '{operation}'."
        )

    max_sync, max_job = _SPATIAL_LIMITS[operation]
    if n_units > max_job:
        raise AnalysisTooLargeError(
            f"La operación '{operation}' con {n_units} unidades excede el máximo permitido "
            f"({max_job} unidades)."
        )

    mode = "sync" if n_units <= max_sync else "job"
    sec_per_unit = _SECONDS_PER_UNIT.get(operation, 5.0e-4)
    estimated_seconds = round(max(0.005, n_units * sec_per_unit), 4)
    estimated_memory_mb = round(max(4.0, 8.0 + n_units * 0.008), 2)
    reason = (
        None
        if mode == "sync"
        else f"Supera el límite síncrono ({max_sync} unidades); requiere job asíncrono."
    )
    return OperationCostEstimate(
        operation=operation,
        n_units=n_units,
        mode=mode,
        estimated_seconds=estimated_seconds,
        estimated_memory_mb=estimated_memory_mb,
        max_sync_units=max_sync,
        max_job_units=max_job,
        reason=reason,
    )
