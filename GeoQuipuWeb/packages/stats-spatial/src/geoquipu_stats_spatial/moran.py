"""Cálculo del índice global I de Moran y diagrama de dispersión [SPEC-04 §2]."""

from __future__ import annotations

import math
import time
from typing import Literal

import esda
import numpy as np
from libpysal.weights import lag_spatial
from pydantic import BaseModel, ConfigDict, Field

from geoquipu_core import (
    AnalysisContext,
    OperationResult,
    OperationSummary,
    build_analysis_cache_key,
)
from geoquipu_stats_spatial._spatial_prep import (
    MORAN_RNG_LOCK,
    SpatialInput,
    build_spatial_provenance,
    prepare_spatial_analysis,
    scatter_quadrant,
)
from geoquipu_stats_spatial.cost import estimate_spatial_cost
from geoquipu_stats_spatial.weights import WeightsSpec


class MoranGlobalParams(BaseModel):
    """Parámetros de entrada para el índice global I de Moran [SPEC-04 §2]."""

    model_config = ConfigDict(extra="forbid")

    geo_id_col: str = "geo_id"
    name_col: str | None = "nombre"
    value_col: str = "value"
    den_col: str | None = "den"
    lon_col: str | None = "lon"
    lat_col: str | None = "lat"
    weights: WeightsSpec = Field(default_factory=WeightsSpec)
    gal_text: str | None = None
    permutations: int = Field(default=999, ge=0, le=9999)
    seed: int | None = None


class MoranScatterPoint(BaseModel):
    """Punto estandarizado (z, Wz) para el diagrama de dispersión de Moran."""

    model_config = ConfigDict(extra="forbid")

    geo_id: str
    nombre: str | None = None
    value: float
    z: float
    wz: float
    quadrant: Literal[1, 2, 3, 4]


class MoranGlobalSummary(OperationSummary):
    """Estadísticos globales de autocorrelación espacial I de Moran."""

    moran_i: float
    expected_i: float
    z_norm: float
    p_norm: float
    z_sim: float | None = None
    p_sim: float | None = None
    permutations: int
    seed: int
    n_islands_initial: int
    n_islands_final: int
    weights_type: str
    islands_policy: str


class MoranGlobalResult(OperationResult[MoranGlobalSummary, MoranScatterPoint]):
    """Salida estructurada completa de `moran_global`."""


def moran_global(
    data: SpatialInput,
    params: MoranGlobalParams | None = None,
    *,
    context: AnalysisContext | None = None,
) -> MoranGlobalResult:
    """Calcula el índice global I de Moran y puntos (z, Wz) para diagrama de dispersión."""
    t0 = time.perf_counter()
    cfg = params or MoranGlobalParams()
    ctx = context or AnalysisContext()
    seed = cfg.seed if cfg.seed is not None else ctx.random_seed

    prep = prepare_spatial_analysis(
        data,
        geo_id_col=cfg.geo_id_col,
        value_col=cfg.value_col,
        name_col=cfg.name_col,
        den_col=cfg.den_col,
        lon_col=cfg.lon_col,
        lat_col=cfg.lat_col,
        weights_spec=cfg.weights,
        gal_text=cfg.gal_text,
        context=ctx,
        operation="moran_global",
    )

    with MORAN_RNG_LOCK:
        prev_state = np.random.get_state()
        try:
            np.random.seed(seed)
            moran = esda.Moran(
                prep.values_array,
                prep.prepared_weights.w,
                transformation=cfg.weights.transformation,
                permutations=cfg.permutations,
            )
        finally:
            np.random.set_state(prev_state)

    z_arr = np.asarray(moran.z, dtype=float)
    wz_arr = np.asarray(lag_spatial(prep.prepared_weights.w, z_arr), dtype=float)

    points = [
        MoranScatterPoint(
            geo_id=rec.geo_id,
            nombre=rec.nombre,
            value=rec.value,
            z=float(z_arr[i]),
            wz=float(wz_arr[i]),
            quadrant=scatter_quadrant(float(z_arr[i]), float(wz_arr[i])),
        )
        for i, rec in enumerate(prep.records)
    ]

    z_sim = float(moran.z_sim) if cfg.permutations > 0 and hasattr(moran, "z_sim") else None
    p_sim = float(moran.p_sim) if cfg.permutations > 0 and hasattr(moran, "p_sim") else None
    if z_sim is not None and not math.isfinite(z_sim):
        z_sim = None

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    provenance = build_spatial_provenance(
        context=ctx,
        prep=prep,
        methods=["moran_global"],
        seed=seed,
        warnings=prep.warnings,
        execution_ms=elapsed_ms,
    )
    summary = MoranGlobalSummary(
        operation="moran_global",
        n_units=prep.n_input_units,
        n_valid=len(points),
        n_suppressed=prep.n_suppressed,
        n_low_reliability=0,
        moran_i=float(moran.I),
        expected_i=float(moran.EI),
        z_norm=float(moran.z_norm),
        p_norm=float(moran.p_norm),
        z_sim=z_sim,
        p_sim=p_sim,
        permutations=cfg.permutations,
        seed=seed,
        n_islands_initial=prep.prepared_weights.n_islands_initial,
        n_islands_final=prep.prepared_weights.n_islands_final,
        weights_type=prep.prepared_weights.weights_type,
        islands_policy=prep.prepared_weights.islands_policy,
    )
    cache_key = build_analysis_cache_key(
        release_id=ctx.release_id,
        operation="moran_global",
        params=cfg,
        dataset_id=ctx.dataset_id,
        geo_level=ctx.geo_level,
        territory_scope=ctx.territory_scope,
        metric_id=ctx.metric_id,
    )
    return MoranGlobalResult(
        values=points,
        summary=summary,
        warnings=prep.warnings,
        provenance=provenance,
        cache_key=cache_key,
        cost_estimate=estimate_spatial_cost("moran_global", len(points)),
    )
