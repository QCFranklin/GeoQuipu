"""Estimación de costo computacional para estadística clásica [SPEC-04 §3, ARCH-03 §2]."""

from __future__ import annotations

from geoquipu_core import AnalysisPreconditionFailedError, OperationCostEstimate

_CLASSIC_SYNC_LIMITS: dict[str, int | None] = {
    "wilson_ci": None,
    "empirical_bayes": None,
    "mann_whitney": 100_000,
    "kruskal_wallis": 100_000,
    "ks_two_sample": 100_000,
    "theil_l": 100_000,
    "gini": 100_000,
    "atkinson": 100_000,
    "direct_standardization": 100_000,
    "indirect_standardization": 100_000,
    "pca_mca": 50_000,
    "hcpc": 50_000,
    "svy_summary": 50_000,
    "svy_glm": 20_000,
    "sae_fh": 5_000,
}

_SECONDS_PER_UNIT: dict[str, float] = {
    "wilson_ci": 1.2e-5,
    "empirical_bayes": 2.0e-5,
    "mann_whitney": 5.0e-5,
    "kruskal_wallis": 6.0e-5,
    "ks_two_sample": 5.0e-5,
    "theil_l": 4.0e-5,
    "gini": 4.0e-5,
    "atkinson": 4.0e-5,
    "direct_standardization": 3.0e-5,
    "indirect_standardization": 3.0e-5,
    "pca_mca": 2.5e-4,
    "hcpc": 5.0e-4,
    "svy_summary": 1.5e-4,
    "svy_glm": 4.0e-4,
    "sae_fh": 1.0e-3,
}


def estimate_classic_cost(operation: str, n_units: int) -> OperationCostEstimate:
    """Estima tiempo, memoria y modo síncrono/job para una operación clásica [SPEC-04 §3]."""
    if n_units < 0:
        raise AnalysisPreconditionFailedError("El número de unidades debe ser no negativo.")
    if operation not in _CLASSIC_SYNC_LIMITS:
        raise AnalysisPreconditionFailedError(
            f"Operación de estadística clásica no reconocida: '{operation}'."
        )

    max_sync = _CLASSIC_SYNC_LIMITS[operation]
    mode = "sync" if (max_sync is None or n_units <= max_sync) else "job"
    sec_per_unit = _SECONDS_PER_UNIT.get(operation, 5.0e-5)
    estimated_seconds = round(max(0.001, n_units * sec_per_unit), 4)
    estimated_memory_mb = round(max(1.0, 2.0 + n_units * 0.0012), 2)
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
        max_job_units=None,
        reason=reason,
    )
