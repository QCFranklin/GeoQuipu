"""Proporciones con IC de Wilson y suavizamiento Bayes Empírico [SPEC-04 §1]."""

from __future__ import annotations

import math
import time
from collections import defaultdict

import numpy as np
from pydantic import BaseModel, ConfigDict, Field
from scipy.stats import norm

from geoquipu_core import (
    AnalysisContext,
    AnalysisPreconditionFailedError,
    OperationResult,
    OperationSummary,
    QualityFlag,
    build_analysis_cache_key,
)
from geoquipu_stats_classic._helpers import (
    TabularInput,
    build_classic_provenance,
    parse_rate_rows,
    to_polars_frame,
)
from geoquipu_stats_classic.cost import estimate_classic_cost


def wilson_proportion_ci(
    num: float,
    den: float,
    *,
    confidence: float = 0.95,
) -> tuple[float, float, float]:
    """Calcula proporción e intervalo de confianza de Wilson sin corrección de continuidad."""
    if not (0.0 < confidence < 1.0):
        raise ValueError("El nivel de confianza debe estar en (0, 1).")
    if not (math.isfinite(num) and math.isfinite(den)):
        raise ValueError("Numerador y denominador deben ser finitos.")
    if den <= 0.0:
        raise ValueError("El denominador debe ser mayor que cero.")
    if num < 0.0 or num > den + 1e-12:
        raise ValueError("El numerador debe cumplir 0 <= num <= den.")

    p = min(1.0, max(0.0, num / den))
    z = float(norm.ppf(0.5 + confidence / 2.0))
    z2 = z * z
    denom = 1.0 + z2 / den
    center = (p + z2 / (2.0 * den)) / denom
    half = (z / denom) * math.sqrt((p * (1.0 - p)) / den + z2 / (4.0 * den * den))
    ci_low = 0.0 if p == 0.0 else max(0.0, min(p, center - half))
    ci_high = 1.0 if p == 1.0 else min(1.0, max(p, center + half))
    return p, ci_low, ci_high


class WilsonParams(BaseModel):
    """Parámetros para el cálculo territorial de intervalos de Wilson."""

    model_config = ConfigDict(extra="forbid")

    geo_id_col: str = "geo_id"
    name_col: str | None = "nombre"
    num_col: str = "num"
    den_col: str = "den"
    confidence: float = Field(default=0.95, gt=0.0, lt=1.0)
    per: float = Field(default=1.0, gt=0.0)


class WilsonRow(BaseModel):
    """Resultado de proporción e IC de Wilson para una unidad geográfica."""

    model_config = ConfigDict(extra="forbid")

    geo_id: str
    nombre: str | None = None
    num: float | None = None
    den: float | None = None
    estimate: float | None = None
    ci_low: float | None = None
    ci_high: float | None = None
    suppressed: bool = False
    quality_flags: list[QualityFlag] = Field(default_factory=list)


class WilsonSummary(OperationSummary):
    """Resumen agregado del análisis de proporciones con IC de Wilson."""

    confidence: float
    per: float
    pooled_estimate: float | None = None
    pooled_ci_low: float | None = None
    pooled_ci_high: float | None = None
    total_num: float
    total_den: float


class WilsonResult(OperationResult[WilsonSummary, WilsonRow]):
    """Salida estructurada completa de `wilson_ci`."""


def wilson_ci(
    data: TabularInput,
    params: WilsonParams | None = None,
    *,
    context: AnalysisContext | None = None,
) -> WilsonResult:
    """Calcula proporciones e intervalos de confianza de Wilson por unidad territorial."""
    t0 = time.perf_counter()
    cfg = params or WilsonParams()
    ctx = context or AnalysisContext()

    frame = to_polars_frame(data, [cfg.geo_id_col, cfg.num_col, cfg.den_col], min_rows=1)
    parsed = parse_rate_rows(
        frame,
        geo_id_col=cfg.geo_id_col,
        name_col=cfg.name_col,
        parent_col=None,
        num_col=cfg.num_col,
        den_col=cfg.den_col,
        min_cell=ctx.min_cell,
    )

    rows: list[WilsonRow] = []
    n_suppressed = 0
    n_low_rel = 0
    n_excluded = 0
    total_num = 0.0
    total_den = 0.0

    for item in parsed:
        if item.excluded:
            n_excluded += 1
        if item.suppressed or item.num is None or item.den is None:
            n_suppressed += 1
            rows.append(
                WilsonRow(
                    geo_id=item.geo_id,
                    nombre=item.nombre,
                    suppressed=True,
                    quality_flags=item.flags,
                )
            )
            continue

        if QualityFlag.LOW_RELIABILITY in item.flags:
            n_low_rel += 1

        p_hat, ci_low, ci_high = wilson_proportion_ci(
            item.num,
            item.den,
            confidence=cfg.confidence,
        )
        total_num += item.num
        total_den += item.den
        rows.append(
            WilsonRow(
                geo_id=item.geo_id,
                nombre=item.nombre,
                num=item.num,
                den=item.den,
                estimate=p_hat * cfg.per,
                ci_low=ci_low * cfg.per,
                ci_high=ci_high * cfg.per,
                suppressed=False,
                quality_flags=item.flags,
            )
        )

    pooled_est: float | None = None
    pooled_low: float | None = None
    pooled_high: float | None = None
    if total_den > 0.0:
        p_pool, l_pool, h_pool = wilson_proportion_ci(
            min(total_num, total_den),
            total_den,
            confidence=cfg.confidence,
        )
        pooled_est = p_pool * cfg.per
        pooled_low = l_pool * cfg.per
        pooled_high = h_pool * cfg.per

    warnings: list[str] = []
    if n_suppressed > 0:
        warnings.append(
            f"{n_suppressed} unidad(es) fueron suprimidas por tener denominador nulo "
            f"o menor al mínimo confidencial ({ctx.min_cell})."
        )
    if n_low_rel > 0:
        warnings.append(
            f"{n_low_rel} unidad(es) presentan baja confiabilidad (n < 30); "
            "considere aplicar suavizamiento Bayes Empírico para estabilizar las tasas."
        )

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    provenance = build_classic_provenance(
        context=ctx,
        methods=["wilson_ci"],
        n_units=len(rows),
        n_suppressed=n_suppressed,
        n_observations_valid=round(total_den),
        n_excluded=n_excluded,
        warnings=warnings,
        execution_ms=elapsed_ms,
    )
    summary = WilsonSummary(
        operation="wilson_ci",
        n_units=len(rows),
        n_valid=len(rows) - n_suppressed,
        n_suppressed=n_suppressed,
        n_low_reliability=n_low_rel,
        confidence=cfg.confidence,
        per=cfg.per,
        pooled_estimate=pooled_est,
        pooled_ci_low=pooled_low,
        pooled_ci_high=pooled_high,
        total_num=total_num,
        total_den=total_den,
    )
    cache_key = build_analysis_cache_key(
        release_id=ctx.release_id,
        operation="wilson_ci",
        params=cfg,
        dataset_id=ctx.dataset_id,
        geo_level=ctx.geo_level,
        territory_scope=ctx.territory_scope,
        metric_id=ctx.metric_id,
    )
    return WilsonResult(
        values=rows,
        summary=summary,
        warnings=warnings,
        provenance=provenance,
        cache_key=cache_key,
        cost_estimate=estimate_classic_cost("wilson_ci", len(rows)),
    )


class EmpiricalBayesParams(BaseModel):
    """Parámetros para suavizamiento Bayes Empírico global de Marshall [SPEC-04 §1.2]."""

    model_config = ConfigDict(extra="forbid")

    geo_id_col: str = "geo_id"
    name_col: str | None = "nombre"
    parent_col: str | None = "parent_geo_id"
    num_col: str = "num"
    den_col: str = "den"
    by_parent: bool = True
    per: float = Field(default=1.0, gt=0.0)


class EmpiricalBayesRow(BaseModel):
    """Tasa cruda y suavizada por Bayes Empírico para una unidad geográfica."""

    model_config = ConfigDict(extra="forbid")

    geo_id: str
    nombre: str | None = None
    group_id: str | None = None
    num: float | None = None
    den: float | None = None
    raw_rate: float | None = None
    eb_rate: float | None = None
    shrinkage_weight: float | None = None
    prior_mean: float | None = None
    suppressed: bool = False
    quality_flags: list[QualityFlag] = Field(default_factory=list)


class EmpiricalBayesGroupStats(BaseModel):
    """Parámetros estimados por método de momentos de Marshall para un grupo."""

    model_config = ConfigDict(extra="forbid")

    group_id: str
    n_units: int = Field(ge=1)
    prior_mean: float
    prior_variance: float
    mean_population: float
    mean_weight: float


class EmpiricalBayesSummary(OperationSummary):
    """Resumen agregado del suavizamiento Bayes Empírico."""

    by_parent: bool
    per: float
    n_groups: int = Field(ge=0)
    groups: list[EmpiricalBayesGroupStats]


class EmpiricalBayesResult(OperationResult[EmpiricalBayesSummary, EmpiricalBayesRow]):
    """Salida estructurada completa de `empirical_bayes`."""


def _marshall_eb_group(
    nums: np.ndarray,
    dens: np.ndarray,
) -> tuple[float, float, float, np.ndarray, np.ndarray, np.ndarray]:
    """Calcula mu, sigma2, n_bar, r_i, w_i y theta_i de Marshall sobre arreglos vectorizados."""
    total_den = float(dens.sum())
    total_num = float(nums.sum())
    mu = total_num / total_den
    n_bar = float(dens.mean())
    raw_rates = nums / dens
    sample_var = float(np.sum(dens * np.square(raw_rates - mu)) / total_den)
    alpha_adj = (mu / n_bar) if n_bar > 0.0 else 0.0
    sigma2 = max(0.0, sample_var - alpha_adj)

    if sigma2 == 0.0 or mu == 0.0:
        weights = np.zeros_like(raw_rates)
        eb_rates = np.full_like(raw_rates, mu)
    else:
        weights = sigma2 / (sigma2 + (mu / dens))
        weights = np.clip(weights, 0.0, 1.0)
        eb_rates = weights * raw_rates + (1.0 - weights) * mu

    return mu, sigma2, n_bar, raw_rates, weights, eb_rates


def empirical_bayes(
    data: TabularInput,
    params: EmpiricalBayesParams | None = None,
    *,
    context: AnalysisContext | None = None,
) -> EmpiricalBayesResult:
    """Suaviza tasas por método de momentos Bayes Empírico de Marshall [SPEC-04 §1.2]."""
    t0 = time.perf_counter()
    cfg = params or EmpiricalBayesParams()
    ctx = context or AnalysisContext()

    frame = to_polars_frame(data, [cfg.geo_id_col, cfg.num_col, cfg.den_col], min_rows=1)
    use_parent = bool(cfg.by_parent and cfg.parent_col and cfg.parent_col in frame.columns)

    warnings: list[str] = []
    if cfg.by_parent and (not cfg.parent_col or cfg.parent_col not in frame.columns):
        warnings.append(
            "Columna de territorio padre ausente; se calculó Bayes Empírico con prior global único."
        )

    parsed = parse_rate_rows(
        frame,
        geo_id_col=cfg.geo_id_col,
        name_col=cfg.name_col,
        parent_col=cfg.parent_col if use_parent else None,
        num_col=cfg.num_col,
        den_col=cfg.den_col,
        min_cell=ctx.min_cell,
    )

    grouped_indices: dict[str, list[int]] = defaultdict(list)
    n_suppressed = 0
    n_low_rel = 0
    n_excluded = 0
    total_valid_den = 0

    for idx, item in enumerate(parsed):
        if item.excluded:
            n_excluded += 1
        if item.suppressed or item.num is None or item.den is None:
            n_suppressed += 1
            continue
        if QualityFlag.LOW_RELIABILITY in item.flags:
            n_low_rel += 1
        total_valid_den += round(item.den)
        grouped_indices[item.group_id].append(idx)

    if not grouped_indices:
        raise AnalysisPreconditionFailedError(
            "No existen unidades válidas (no suprimidas) para estimar el modelo Bayes Empírico."
        )

    computed: dict[int, tuple[float, float, float, float]] = {}
    group_stats: list[EmpiricalBayesGroupStats] = []
    zero_var_groups: list[str] = []

    for group_id in sorted(grouped_indices):
        indices = grouped_indices[group_id]
        nums = np.array([parsed[i].num for i in indices], dtype=float)
        dens = np.array([parsed[i].den for i in indices], dtype=float)
        mu, sigma2, n_bar, raw_rates, weights, eb_rates = _marshall_eb_group(nums, dens)

        if sigma2 == 0.0:
            zero_var_groups.append(group_id)

        group_stats.append(
            EmpiricalBayesGroupStats(
                group_id=group_id,
                n_units=len(indices),
                prior_mean=mu * cfg.per,
                prior_variance=sigma2,
                mean_population=n_bar,
                mean_weight=float(weights.mean()),
            )
        )
        for pos, row_idx in enumerate(indices):
            computed[row_idx] = (
                float(raw_rates[pos]) * cfg.per,
                float(eb_rates[pos]) * cfg.per,
                float(weights[pos]),
                mu * cfg.per,
            )

    rows: list[EmpiricalBayesRow] = []
    for idx, item in enumerate(parsed):
        if item.suppressed or item.num is None or item.den is None:
            rows.append(
                EmpiricalBayesRow(
                    geo_id=item.geo_id,
                    nombre=item.nombre,
                    group_id=item.group_id if use_parent else None,
                    suppressed=True,
                    quality_flags=item.flags,
                )
            )
            continue
        raw_rate, eb_rate, weight, mu_scaled = computed[idx]
        rows.append(
            EmpiricalBayesRow(
                geo_id=item.geo_id,
                nombre=item.nombre,
                group_id=item.group_id if use_parent else None,
                num=item.num,
                den=item.den,
                raw_rate=raw_rate,
                eb_rate=eb_rate,
                shrinkage_weight=weight,
                prior_mean=mu_scaled,
                suppressed=False,
                quality_flags=item.flags,
            )
        )

    if n_suppressed > 0:
        warnings.append(
            f"{n_suppressed} unidad(es) suprimida(s) por secreto estadístico "
            f"(denominador < {ctx.min_cell} o nulo) fueron excluidas de la estimación."
        )
    if n_low_rel > 0:
        warnings.append(
            f"{n_low_rel} unidad(es) tienen población base < 30; sus tasas crudas fueron "
            "contraídas hacia la media regional."
        )
    if zero_var_groups:
        warnings.append(
            "Varianza entre áreas estimada en 0 para grupo(s): "
            + ", ".join(zero_var_groups[:5])
            + ("" if len(zero_var_groups) <= 5 else "...")
            + "; las tasas suavizadas convergen a la media del prior."
        )

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    provenance = build_classic_provenance(
        context=ctx,
        methods=["empirical_bayes_marshall"],
        n_units=len(rows),
        n_suppressed=n_suppressed,
        n_observations_valid=total_valid_den,
        n_excluded=n_excluded,
        warnings=warnings,
        execution_ms=elapsed_ms,
    )
    summary = EmpiricalBayesSummary(
        operation="empirical_bayes",
        n_units=len(rows),
        n_valid=len(rows) - n_suppressed,
        n_suppressed=n_suppressed,
        n_low_reliability=n_low_rel,
        by_parent=use_parent,
        per=cfg.per,
        n_groups=len(group_stats),
        groups=group_stats,
    )
    cache_key = build_analysis_cache_key(
        release_id=ctx.release_id,
        operation="empirical_bayes",
        params=cfg,
        dataset_id=ctx.dataset_id,
        geo_level=ctx.geo_level,
        territory_scope=ctx.territory_scope,
        metric_id=ctx.metric_id,
    )
    return EmpiricalBayesResult(
        values=rows,
        summary=summary,
        warnings=warnings,
        provenance=provenance,
        cache_key=cache_key,
        cost_estimate=estimate_classic_cost("empirical_bayes", len(rows)),
    )
