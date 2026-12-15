"""Ejecutores puros y serializables (picklables) para ProcessPoolExecutor y Dramatiq."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from libpysal.weights import W

from geoquipu_core import AnalysisContext
from geoquipu_stats_classic import (
    EmpiricalBayesParams,
    WilsonParams,
    empirical_bayes,
    wilson_ci,
)
from geoquipu_stats_spatial import (
    LisaParams,
    MoranGlobalParams,
    lisa_local,
    moran_global,
    parse_gal_text,
)

# Caché local por proceso worker para evitar re-parsear `.gal` nacionales en cada llamada
_WORKER_GAL_WEIGHTS: dict[str, W] = {}


def _load_worker_weights(gal_path_str: str | None) -> W | None:
    if not gal_path_str:
        return None
    cached = _WORKER_GAL_WEIGHTS.get(gal_path_str)
    if cached is not None:
        return cached
    path = Path(gal_path_str)
    if not path.is_file():
        return None
    weights = parse_gal_text(path.read_text(encoding="utf-8"))
    _WORKER_GAL_WEIGHTS[gal_path_str] = weights
    return weights


def execute_classic_worker(
    operation: str,
    rows: list[dict[str, Any]],
    params_dict: dict[str, Any],
    context_dict: dict[str, Any],
) -> dict[str, Any]:
    """Ejecuta `wilson_ci` o `empirical_bayes` dentro de un proceso trabajador."""
    ctx = AnalysisContext.model_validate(context_dict)
    if operation == "wilson_ci":
        params = WilsonParams.model_validate(params_dict)
        result = wilson_ci(rows, params, context=ctx)
        return result.model_dump(mode="json")
    if operation == "empirical_bayes":
        params_eb = EmpiricalBayesParams.model_validate(params_dict)
        result_eb = empirical_bayes(rows, params_eb, context=ctx)
        return result_eb.model_dump(mode="json")
    raise ValueError(f"Operación clásica no soportada: `{operation}`.")


def execute_spatial_worker(
    operation: str,
    rows: list[dict[str, Any]],
    params_dict: dict[str, Any],
    context_dict: dict[str, Any],
    gal_path_str: str | None = None,
) -> dict[str, Any]:
    """Ejecuta `moran_global` o `lisa_local` usando `.gal` pre-parseado por worker."""
    weights = None if params_dict.get("gal_text") else _load_worker_weights(gal_path_str)
    ctx = AnalysisContext.model_validate(context_dict).model_copy(update={"weights": weights})

    if operation == "moran_global":
        params = MoranGlobalParams.model_validate(params_dict)
        result = moran_global(rows, params, context=ctx)
        return result.model_dump(mode="json")
    if operation == "lisa_local":
        params_lisa = LisaParams.model_validate(params_dict)
        result_lisa = lisa_local(rows, params_lisa, context=ctx)
        return result_lisa.model_dump(mode="json")
    raise ValueError(f"Operación espacial no soportada: `{operation}`.")
