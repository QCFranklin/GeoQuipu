"""Indicadores locales LISA (I local de Moran) con control FDR [SPEC-04 §2]."""

from __future__ import annotations

import time
from typing import Literal, cast

import esda
import numpy as np
from libpysal.weights import lag_spatial
from pydantic import BaseModel, ConfigDict, Field
from scipy.stats import false_discovery_control

from geoquipu_core import (
    AnalysisContext,
    OperationResult,
    OperationSummary,
    build_analysis_cache_key,
)
from geoquipu_stats_spatial._spatial_prep import (
    QUADRANT_LABELS,
    ClusterLabel,
    SpatialInput,
    build_spatial_provenance,
    prepare_spatial_analysis,
)
from geoquipu_stats_spatial.cost import estimate_spatial_cost
from geoquipu_stats_spatial.weights import WeightsSpec


class LisaParams(BaseModel):
    """Parámetros de entrada para análisis LISA local con FDR [SPEC-04 §2]."""

    model_config = ConfigDict(extra="forbid")

    geo_id_col: str = "geo_id"
    name_col: str | None = "nombre"
    value_col: str = "value"
    den_col: str | None = "den"
    lon_col: str | None = "lon"
    lat_col: str | None = "lat"
    weights: WeightsSpec = Field(default_factory=WeightsSpec)
    gal_text: str | None = None
    permutations: int = Field(default=999, ge=99, le=9999)
    alpha: float = Field(default=0.05, gt=0.0, lt=0.5)
    apply_fdr: bool = True
    seed: int | None = None


class LisaUnitRow(BaseModel):
    """Indicador LISA local y clasificación de clúster para una unidad territorial."""

    model_config = ConfigDict(extra="forbid")

    geo_id: str
    nombre: str | None = None
    value: float
    z: float
    wz: float
    local_i: float
    p_sim: float
    p_fdr: float
    significant: bool
    quadrant: Literal[0, 1, 2, 3, 4]
    cluster_label: ClusterLabel
    is_island: bool = False


class LisaSummary(OperationSummary):
    """Resumen agregado de clústeres locales LISA y control FDR."""

    alpha: float
    apply_fdr: bool
    permutations: int
    seed: int
    mean_local_i: float
    n_significant: int
    cluster_counts: dict[str, int]
    n_islands_initial: int
    n_islands_final: int
    weights_type: str
    islands_policy: str


class LisaResult(OperationResult[LisaSummary, LisaUnitRow]):
    """Salida estructurada completa de `lisa_local`."""


def lisa_local(
    data: SpatialInput,
    params: LisaParams | None = None,
    *,
    context: AnalysisContext | None = None,
) -> LisaResult:
    """Calcula LISA (I local de Moran) con corrección FDR Benjamini-Hochberg por defecto."""
    t0 = time.perf_counter()
    cfg = params or LisaParams()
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
        operation="lisa_local",
    )

    with np.errstate(divide="ignore", invalid="ignore"):
        lisa = esda.Moran_Local(
            prep.values_array,
            prep.prepared_weights.w,
            transformation=cfg.weights.transformation,
            permutations=cfg.permutations,
            geoda_quads=False,
            seed=seed,
            alternative="directed",
        )

    z_arr = np.asarray(lisa.z, dtype=float)
    wz_arr = np.asarray(lag_spatial(prep.prepared_weights.w, z_arr), dtype=float)
    local_is = np.asarray(lisa.Is, dtype=float)
    p_sim_arr = np.asarray(lisa.p_sim, dtype=float)
    p_fdr_arr = np.asarray(false_discovery_control(p_sim_arr, method="bh"), dtype=float)
    raw_quads = np.asarray(lisa.q, dtype=int)
    initial_islands = set(prep.prepared_weights.island_ids)

    counts: dict[str, int] = {"NS": 0, "HH": 0, "LH": 0, "LL": 0, "HL": 0}
    rows: list[LisaUnitRow] = []
    n_significant = 0

    for i, rec in enumerate(prep.records):
        p_sim = float(p_sim_arr[i])
        p_fdr = float(p_fdr_arr[i])
        p_effective = p_fdr if cfg.apply_fdr else p_sim
        significant = p_effective < cfg.alpha
        quadrant_int = int(raw_quads[i]) if significant else 0
        if quadrant_int not in QUADRANT_LABELS:
            quadrant_int = 0
        quadrant = cast(Literal[0, 1, 2, 3, 4], quadrant_int)
        label = QUADRANT_LABELS[quadrant_int]
        counts[label] += 1
        if significant:
            n_significant += 1

        rows.append(
            LisaUnitRow(
                geo_id=rec.geo_id,
                nombre=rec.nombre,
                value=rec.value,
                z=float(z_arr[i]),
                wz=float(wz_arr[i]),
                local_i=float(local_is[i]),
                p_sim=p_sim,
                p_fdr=p_fdr,
                significant=significant,
                quadrant=quadrant,
                cluster_label=label,
                is_island=rec.geo_id in initial_islands,
            )
        )

    warnings = list(prep.warnings)
    if cfg.apply_fdr:
        warnings.append(
            f"Corrección por comparaciones múltiples Benjamini-Hochberg (FDR < {cfg.alpha}) "
            "aplicada por defecto."
        )
    else:
        warnings.append(
            "ADVERTENCIA: corrección FDR desactivada; la tasa de falsos descubrimientos "
            "aumenta con el número de unidades analizadas."
        )

    methods = ["lisa_local", "fdr_bh"] if cfg.apply_fdr else ["lisa_local"]
    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    provenance = build_spatial_provenance(
        context=ctx,
        prep=prep,
        methods=methods,
        seed=seed,
        warnings=warnings,
        execution_ms=elapsed_ms,
    )
    summary = LisaSummary(
        operation="lisa_local",
        n_units=prep.n_input_units,
        n_valid=len(rows),
        n_suppressed=prep.n_suppressed,
        n_low_reliability=0,
        alpha=cfg.alpha,
        apply_fdr=cfg.apply_fdr,
        permutations=cfg.permutations,
        seed=seed,
        mean_local_i=float(np.mean(local_is)),
        n_significant=n_significant,
        cluster_counts=counts,
        n_islands_initial=prep.prepared_weights.n_islands_initial,
        n_islands_final=prep.prepared_weights.n_islands_final,
        weights_type=prep.prepared_weights.weights_type,
        islands_policy=prep.prepared_weights.islands_policy,
    )
    cache_key = build_analysis_cache_key(
        release_id=ctx.release_id,
        operation="lisa_local",
        params=cfg,
        dataset_id=ctx.dataset_id,
        geo_level=ctx.geo_level,
        territory_scope=ctx.territory_scope,
        metric_id=ctx.metric_id,
    )
    return LisaResult(
        values=rows,
        summary=summary,
        warnings=warnings,
        provenance=provenance,
        cache_key=cache_key,
        cost_estimate=estimate_spatial_cost("lisa_local", len(rows)),
    )
