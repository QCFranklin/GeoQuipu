"""Estimadores de diseño muestral complejo (ENAHO/ENDES) sobre `svy` [SPEC-04 §1.7]."""

from __future__ import annotations

import math
import time
from typing import Any, Literal, cast

import polars as pl
import svy
from pydantic import BaseModel, ConfigDict, Field

from geoquipu_core import (
    AnalysisContext,
    AnalysisPreconditionFailedError,
    OperationResult,
    OperationSummary,
    QualityFlag,
    build_analysis_cache_key,
    evaluate_cell_quality,
)
from geoquipu_stats_classic._helpers import TabularInput, build_classic_provenance, to_polars_frame
from geoquipu_stats_classic.cost import estimate_classic_cost


class SurveyDesignSpec(BaseModel):
    """Especificación declarativa del diseño muestral complejo INEI."""

    model_config = ConfigDict(extra="forbid")

    psu_col: str = "conglome"
    strata_col: str | None = "estrato"
    weight_col: str = "factor07"
    singleton: Literal["center", "scale", "skip", "self_representing"] = "center"
    deff_ref: Literal["wr", "wor"] = "wr"


class SurveyEstimateParams(BaseModel):
    """Parámetros de estimación ponderada por dominio territorial."""

    model_config = ConfigDict(extra="forbid")

    estimator: Literal["proportion", "mean", "median", "ratio", "total"] = "mean"
    value_col: str
    denominator_col: str | None = None
    positive_value: int | float | str = 1
    domain_col: str | None = "geo_id"
    name_col: str | None = "nombre"
    confidence: float = Field(default=0.95, gt=0.0, lt=1.0)
    display_multiplier: float = Field(default=1.0, gt=0.0)


class SurveyEstimateRow(BaseModel):
    """Resultado estimado de encuesta compleja para un dominio o total nacional."""

    model_config = ConfigDict(extra="forbid")

    geo_id: str
    nombre: str | None = None
    estimate: float | None = None
    display_estimate: float | None = None
    se: float | None = None
    ci_low: float | None = None
    ci_high: float | None = None
    cv_pct: float | None = None
    deff: float | None = None
    df: int | None = None
    n_unweighted: int = Field(ge=0)
    n_weighted: float | None = None
    suppressed: bool = False
    quality_flags: list[QualityFlag] = Field(default_factory=list)


class SurveySummary(OperationSummary):
    """Resumen agregado de una estimación con diseño muestral complejo."""

    estimator: str
    confidence: float
    display_multiplier: float
    n_cv_referencial: int = Field(default=0, ge=0)
    n_cv_no_confiable: int = Field(default=0, ge=0)


def _finite_or_none(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(cast(int | float | str, value))
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _matches_positive(raw: object, positive_value: int | float | str) -> bool:
    if raw is None:
        return False
    if isinstance(raw, bool):
        return raw is bool(positive_value)
    if isinstance(positive_value, int | float) and isinstance(raw, int | float):
        return abs(float(raw) - float(positive_value)) <= 1e-9
    return str(raw).strip() == str(positive_value).strip()


def _select_prop_estimates(estimates: list[Any], positive_value: int | float | str) -> list[Any]:
    """Filtra las estimaciones de `svy.prop` correspondientes a la categoría positiva."""
    by_domain: dict[tuple[Any, ...] | None, list[Any]] = {}
    for est in estimates:
        key = tuple(est.by_level) if getattr(est, "by_level", None) else None
        by_domain.setdefault(key, []).append(est)

    selected: list[Any] = []
    for key, group in by_domain.items():
        match = next(
            (e for e in group if _matches_positive(getattr(e, "y_level", None), positive_value)),
            None,
        )
        if match is not None:
            selected.append(match)
            continue
        # Si ninguna fila del dominio cayó en la categoría positiva (0%), sintetiza fila de 0.0
        template = group[0]
        selected.append(
            type(
                "_ZeroProp",
                (),
                {
                    "by_level": key,
                    "est": 0.0,
                    "se": 0.0,
                    "cv": None,
                    "lci": 0.0,
                    "uci": 0.0,
                    "deff": None,
                    "df": getattr(template, "df", None),
                    "n": sum(int(getattr(e, "n", 0) or 0) for e in group),
                },
            )()
        )
    return selected


def _call_with_deff_fallback(fn: Any, *args: Any, deff_ref: str, **kwargs: Any) -> Any:
    try:
        return fn(*args, deff=deff_ref, **kwargs)
    except svy.SvyError:
        return fn(*args, deff=None, **kwargs)


def _extract_estimates(est_obj: Any) -> list[Any]:
    if isinstance(est_obj, list):
        return list(est_obj[0].estimates) if est_obj else []
    return list(est_obj.estimates)


def estimate_survey(
    data: TabularInput,
    design_spec: SurveyDesignSpec,
    params: SurveyEstimateParams,
    *,
    context: AnalysisContext | None = None,
) -> OperationResult[SurveySummary, SurveyEstimateRow]:
    """Ejecuta estimación ponderada y varianza por Taylor con `svy` sobre Polars."""
    t0 = time.perf_counter()
    ctx = context or AnalysisContext(
        dataset_id="enaho_2024",
        geo_level="departamento",
        source_table="survey_microdata",
        citation="INEI — Encuesta Nacional de Hogares (ENAHO)",
    )

    required = [design_spec.psu_col, design_spec.weight_col, params.value_col]
    if design_spec.strata_col:
        required.append(design_spec.strata_col)
    if params.estimator == "ratio":
        if not params.denominator_col:
            raise AnalysisPreconditionFailedError(
                "El estimador `ratio` requiere especificar `denominator_col`."
            )
        required.append(params.denominator_col)
    if params.domain_col:
        required.append(params.domain_col)

    frame = to_polars_frame(data, required, min_rows=1)

    if params.name_col and params.name_col in frame.columns and params.domain_col:
        name_lookup_df = (
            frame.select([params.domain_col, params.name_col])
            .drop_nulls(subset=[params.domain_col])
            .unique(subset=[params.domain_col], keep="first")
        )
        name_map = {
            str(r[params.domain_col]): (str(r[params.name_col]) if r[params.name_col] else None)
            for r in name_lookup_df.iter_rows(named=True)
        }
    else:
        name_map = {}

    valid_filter = (
        pl.col(design_spec.weight_col).is_not_null()
        & (pl.col(design_spec.weight_col).cast(pl.Float64) > 0.0)
        & pl.col(params.value_col).is_not_null()
        & pl.col(design_spec.psu_col).is_not_null()
    )
    if design_spec.strata_col:
        valid_filter = valid_filter & pl.col(design_spec.strata_col).is_not_null()
    if params.denominator_col:
        valid_filter = valid_filter & (pl.col(params.denominator_col).cast(pl.Float64) > 0.0)
    if params.domain_col:
        valid_filter = valid_filter & pl.col(params.domain_col).is_not_null()

    clean_df = frame.filter(valid_filter)
    n_excluded = frame.height - clean_df.height
    if clean_df.height == 0:
        raise AnalysisPreconditionFailedError(
            "No existen registros válidos con factor de expansión positivo y variables completas."
        )

    cast_exprs: list[pl.Expr] = [
        pl.col(design_spec.weight_col).cast(pl.Float64).alias(design_spec.weight_col),
        pl.col(design_spec.psu_col).cast(pl.String).alias(design_spec.psu_col),
    ]
    if design_spec.strata_col:
        cast_exprs.append(
            pl.col(design_spec.strata_col).cast(pl.String).alias(design_spec.strata_col)
        )
    if params.domain_col:
        cast_exprs.append(pl.col(params.domain_col).cast(pl.String).alias(params.domain_col))
    if params.estimator in {"mean", "median", "total", "ratio"}:
        cast_exprs.append(pl.col(params.value_col).cast(pl.Float64).alias(params.value_col))
    if params.denominator_col:
        cast_exprs.append(
            pl.col(params.denominator_col).cast(pl.Float64).alias(params.denominator_col)
        )
    clean_df = clean_df.with_columns(cast_exprs)

    if params.domain_col:
        counts_df = clean_df.group_by(params.domain_col).agg(
            pl.len().alias("n_unweighted"),
            pl.col(design_spec.weight_col).sum().alias("n_weighted"),
        )
        domain_stats = {
            str(r[params.domain_col]): (int(r["n_unweighted"]), float(r["n_weighted"]))
            for r in counts_df.iter_rows(named=True)
        }
    else:
        domain_stats = {
            ctx.territory_scope or "pais:PER": (
                clean_df.height,
                float(clean_df[design_spec.weight_col].sum()),
            )
        }

    design = svy.Design(
        stratum=design_spec.strata_col,
        psu=design_spec.psu_col,
        wgt=design_spec.weight_col,
        singleton=design_spec.singleton,
    )
    sample = svy.Sample(clean_df, design)
    alpha = round(1.0 - params.confidence, 6)
    by_arg = params.domain_col

    if params.estimator == "proportion":
        est_obj = _call_with_deff_fallback(
            sample.estimation.prop,
            params.value_col,
            by=by_arg,
            ci_method="logit",
            deff_ref=design_spec.deff_ref,
            alpha=alpha,
        )
        raw_estimates = _select_prop_estimates(
            _extract_estimates(est_obj), params.positive_value
        )
    elif params.estimator == "mean":
        est_obj = _call_with_deff_fallback(
            sample.estimation.mean,
            params.value_col,
            by=by_arg,
            deff_ref=design_spec.deff_ref,
            alpha=alpha,
        )
        raw_estimates = _extract_estimates(est_obj)
    elif params.estimator == "total":
        est_obj = _call_with_deff_fallback(
            sample.estimation.total,
            params.value_col,
            by=by_arg,
            deff_ref=design_spec.deff_ref,
            alpha=alpha,
        )
        raw_estimates = _extract_estimates(est_obj)
    elif params.estimator == "ratio":
        assert params.denominator_col is not None
        est_obj = _call_with_deff_fallback(
            sample.estimation.ratio,
            params.value_col,
            params.denominator_col,
            by=by_arg,
            deff_ref=design_spec.deff_ref,
            alpha=alpha,
        )
        raw_estimates = _extract_estimates(est_obj)
    else:
        est_obj = sample.estimation.median(
            params.value_col,
            by=by_arg,
            alpha=alpha,
        )
        raw_estimates = _extract_estimates(est_obj)

    rows: list[SurveyEstimateRow] = []
    warnings: list[str] = []
    n_suppressed = 0
    n_low_rel = 0
    n_cv_ref = 0
    n_cv_bad = 0

    for item in raw_estimates:
        by_lvl = getattr(item, "by_level", None)
        gid = str(by_lvl[0]) if by_lvl else (ctx.territory_scope or "pais:PER")
        n_unw, n_wgt = domain_stats.get(gid, (int(getattr(item, "n", 0) or 0), 0.0))

        est_val = _finite_or_none(getattr(item, "est", None))
        se_val = _finite_or_none(getattr(item, "se", None))
        lci_val = _finite_or_none(getattr(item, "lci", None))
        uci_val = _finite_or_none(getattr(item, "uci", None))
        cv_ratio = _finite_or_none(getattr(item, "cv", None))
        cv_pct = round(cv_ratio * 100.0, 4) if cv_ratio is not None else None
        deff_val = _finite_or_none(getattr(item, "deff", None))
        raw_df = getattr(item, "df", None)
        df_val = int(raw_df) if raw_df is not None else None

        suppressed, flags = evaluate_cell_quality(
            n_unw,
            min_cell=ctx.min_cell,
            cv_pct=cv_pct,
        )
        if QualityFlag.LOW_RELIABILITY in flags:
            n_low_rel += 1
        if QualityFlag.CV_REFERENCIAL in flags:
            n_cv_ref += 1
        if QualityFlag.CV_NO_CONFIABLE in flags:
            n_cv_bad += 1

        if suppressed:
            n_suppressed += 1
            rows.append(
                SurveyEstimateRow(
                    geo_id=gid,
                    nombre=name_map.get(gid),
                    estimate=None,
                    display_estimate=None,
                    se=None,
                    ci_low=None,
                    ci_high=None,
                    cv_pct=cv_pct,
                    deff=None,
                    df=df_val,
                    n_unweighted=n_unw,
                    n_weighted=round(n_wgt, 2),
                    suppressed=True,
                    quality_flags=flags,
                )
            )
            continue

        mult = params.display_multiplier
        rows.append(
            SurveyEstimateRow(
                geo_id=gid,
                nombre=name_map.get(gid),
                estimate=round(est_val, 8) if est_val is not None else None,
                display_estimate=(round(est_val * mult, 4) if est_val is not None else None),
                se=round(se_val * mult, 6) if se_val is not None else None,
                ci_low=round(lci_val * mult, 4) if lci_val is not None else None,
                ci_high=round(uci_val * mult, 4) if uci_val is not None else None,
                cv_pct=cv_pct,
                deff=round(deff_val, 4) if deff_val is not None else None,
                df=df_val,
                n_unweighted=n_unw,
                n_weighted=round(n_wgt, 2),
                suppressed=False,
                quality_flags=flags,
            )
        )

    rows.sort(key=lambda r: r.geo_id)
    if n_cv_ref > 0:
        warnings.append(
            f"{n_cv_ref} dominio(s) presentan CV entre 15% y 30% "
            "(`cv_referencial`): usar con precaución."
        )
    if n_cv_bad > 0:
        warnings.append(
            f"{n_cv_bad} dominio(s) superan CV > 30% "
            "(`cv_no_confiable`): muestra insuficiente para inferencia precisa."
        )
    if any(r.se is None and not r.suppressed for r in rows):
        warnings.append(
            "En al menos un dominio no fue posible estimar el error estándar "
            "(submuestra insuficiente)."
        )

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    summary = SurveySummary(
        operation="svy_summary",
        estimator=params.estimator,
        confidence=params.confidence,
        display_multiplier=params.display_multiplier,
        n_units=len(rows),
        n_valid=len(rows) - n_suppressed,
        n_suppressed=n_suppressed,
        n_low_reliability=n_low_rel,
        n_cv_referencial=n_cv_ref,
        n_cv_no_confiable=n_cv_bad,
    )
    methods = ["taylor_linearization", f"svy_{params.estimator}"]
    if params.estimator == "proportion":
        methods.append("logit_ci")
    elif params.estimator == "median":
        methods.append("woodruff_quantile_ci")

    prov = build_classic_provenance(
        context=ctx,
        methods=methods,
        n_units=len(rows),
        n_suppressed=n_suppressed,
        n_observations_valid=clean_df.height,
        n_excluded=n_excluded,
        warnings=warnings,
        execution_ms=elapsed_ms,
    )
    cache_key = build_analysis_cache_key(
        release_id=ctx.release_id,
        operation="svy_summary",
        params={
            "design": design_spec.model_dump(mode="json"),
            "params": params.model_dump(mode="json"),
        },
        dataset_id=ctx.dataset_id,
        geo_level=ctx.geo_level,
        territory_scope=ctx.territory_scope,
        metric_id=ctx.metric_id,
    )
    cost = estimate_classic_cost("svy_summary", clean_df.height)
    return OperationResult(
        values=rows,
        summary=summary,
        warnings=warnings,
        provenance=prov,
        cache_key=cache_key,
        cost_estimate=cost,
    )
