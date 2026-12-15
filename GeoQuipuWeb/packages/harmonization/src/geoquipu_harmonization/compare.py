"""Servicio de comparación intercensal (`fronteras_constantes` / `reasignacion_espacial`)."""

from __future__ import annotations

import time
from datetime import date
from typing import Literal

import polars as pl

from geoquipu_core import (
    AnalysisPreconditionFailedError,
    AnalysisProvenance,
    ComparabilityLevel,
    CrosswalkNotAvailableError,
    HarmonizationMode,
    HarmonizationProvenance,
    MetricNotComparableError,
    QualityFlag,
    evaluate_cell_quality,
)
from geoquipu_harmonization.builder import validate_crosswalk_invariants
from geoquipu_harmonization.models import (
    HarmonizedComparisonRow,
    IntercensalComparisonResult,
)


def decimal_year(ref_date: date) -> float:
    """Convierte una fecha calendario al año decimal exacto de referencia."""
    year = ref_date.year
    start = date(year, 1, 1)
    end = date(year + 1, 1, 1)
    return year + (ref_date - start).days / (end - start).days


def exact_years_between(date_from: date, date_to: date) -> float:
    """Retorna años decimales exactos transcurridos entre dos fechas censales."""
    delta = decimal_year(date_to) - decimal_year(date_from)
    if delta <= 0.0:
        raise AnalysisPreconditionFailedError(
            f"La fecha destino ({date_to}) debe ser posterior a la fecha origen ({date_from})."
        )
    return delta


def apply_crosswalk(
    df_from: pl.DataFrame,
    df_to: pl.DataFrame,
    crosswalk_df: pl.DataFrame,
    *,
    crosswalk_id: str,
    from_dataset_id: str,
    to_dataset_id: str,
    metric_id: str,
    from_date: date,
    to_date: date,
    comparability: ComparabilityLevel,
    mode: HarmonizationMode = HarmonizationMode.FRONTERAS_CONSTANTES,
    weight_col: Literal["peso_poblacional", "peso_area"] = "peso_poblacional",
    is_proportion: bool = True,
    min_cell: int = 10,
    crosswalk_warning: str | None = None,
    metric_version: int = 1,
    catalog_version: str = "1.0.0",
    release_id: str = "dev",
    citation: str = "INEI — Censos Nacionales (serie armonizada GeoQuipu)",
) -> IntercensalComparisonResult:
    """Alinea dos operativos en el tiempo sobre `num`/`den`, calcula Δpp y CAGR."""
    t0 = time.perf_counter()

    if comparability == ComparabilityLevel.NO_COMPARABLE:
        detail = crosswalk_warning or (
            f"La métrica `{metric_id}` es NO comparable entre "
            f"`{from_dataset_id}` y `{to_dataset_id}`."
        )
        raise MetricNotComparableError(
            detail,
            extensions={
                "metric_id": metric_id,
                "from_dataset_id": from_dataset_id,
                "to_dataset_id": to_dataset_id,
                "comparability": comparability.value,
            },
        )

    cw_sub = crosswalk_df.filter(
        (pl.col("crosswalk_id") == crosswalk_id)
        & (pl.col("source_dataset_id") == from_dataset_id)
        & (pl.col("target_dataset_id") == to_dataset_id)
    )
    if cw_sub.height == 0:
        # En fronteras constantes también se admite agrupación si el orden es inverso;
        # `reasignacion_espacial` solo admite dirección origen → destino.
        if mode == HarmonizationMode.REASIGNACION_ESPACIAL:
            cw_rev = crosswalk_df.filter(
                (pl.col("crosswalk_id") == crosswalk_id)
                & (pl.col("source_dataset_id") == to_dataset_id)
                & (pl.col("target_dataset_id") == from_dataset_id)
            )
            if cw_rev.height > 0:
                raise AnalysisPreconditionFailedError(
                    "REASSIGNMENT_NOT_SUPPORTED: falta la dirección "
                    f"`{to_dataset_id} → {from_dataset_id}`; usa `fronteras_constantes`.",
                    extensions={"code": "REASSIGNMENT_NOT_SUPPORTED"},
                )
        raise CrosswalkNotAvailableError(
            f"Crosswalk `{crosswalk_id}` no disponible para `{from_dataset_id} → {to_dataset_id}`."
        )

    if mode == HarmonizationMode.REASIGNACION_ESPACIAL and weight_col not in cw_sub.columns:
        raise AnalysisPreconditionFailedError(
            f"REASSIGNMENT_NOT_SUPPORTED: falta columna `{weight_col}` en crosswalk.",
            extensions={"code": "REASSIGNMENT_NOT_SUPPORTED"},
        )

    validate_crosswalk_invariants(cw_sub)
    years_elapsed = exact_years_between(from_date, to_date)

    norm_from = df_from.select(
        pl.col("geo_id").cast(pl.String),
        pl.col("num").cast(pl.Float64),
        pl.col("den").cast(pl.Float64),
    )
    norm_to = df_to.select(
        pl.col("geo_id").cast(pl.String),
        pl.col("num").cast(pl.Float64),
        pl.col("den").cast(pl.Float64),
    )

    if mode == HarmonizationMode.FRONTERAS_CONSTANTES:
        map_from = cw_sub.select(
            pl.col("source_geo_id").alias("geo_id"),
            pl.col("harmonized_geo_id").alias("out_geo_id"),
        ).unique()
        map_to = cw_sub.select(
            pl.col("target_geo_id").alias("geo_id"),
            pl.col("harmonized_geo_id").alias("out_geo_id"),
        ).unique()

        agg_from = (
            norm_from.join(map_from, on="geo_id", how="inner")
            .group_by("out_geo_id")
            .agg(
                pl.col("num").sum().alias("num_from"),
                pl.col("den").sum().alias("den_from"),
            )
        )
        agg_to = (
            norm_to.join(map_to, on="geo_id", how="inner")
            .group_by("out_geo_id")
            .agg(
                pl.col("num").sum().alias("num_to"),
                pl.col("den").sum().alias("den_to"),
            )
        )
        geo_level_out = "armonizada"
    else:
        if weight_col not in cw_sub.columns:
            raise AnalysisPreconditionFailedError(
                f"REASSIGNMENT_NOT_SUPPORTED: falta columna `{weight_col}` en crosswalk.",
                extensions={"code": "REASSIGNMENT_NOT_SUPPORTED"},
            )
        agg_from = (
            norm_from.join(
                cw_sub.select(
                    pl.col("source_geo_id").alias("geo_id"),
                    pl.col("target_geo_id").alias("out_geo_id"),
                    pl.col(weight_col).alias("_w"),
                ),
                on="geo_id",
                how="inner",
            )
            .group_by("out_geo_id")
            .agg(
                (pl.col("num") * pl.col("_w")).sum().alias("num_from"),
                (pl.col("den") * pl.col("_w")).sum().alias("den_from"),
            )
        )
        agg_to = norm_to.rename(
            {"geo_id": "out_geo_id", "num": "num_to", "den": "den_to"}
        ).group_by("out_geo_id").agg(
            pl.col("num_to").sum(),
            pl.col("den_to").sum(),
        )
        geo_level_out = "distrito"

    aligned = agg_from.join(agg_to, on="out_geo_id", how="full", coalesce=True).sort("out_geo_id")

    warnings: list[str] = []
    if comparability == ComparabilityLevel.HOMOLOGADA:
        warnings.append(
            crosswalk_warning
            or f"Métrica `{metric_id}` con comparabilidad homologada; interpretar con cautela."
        )
    if mode == HarmonizationMode.REASIGNACION_ESPACIAL:
        warnings.append(
            f"Serie `{from_dataset_id}` reasignada sobre límites `{to_dataset_id}` "
            f"usando ponderador `{weight_col}`."
        )

    rows: list[HarmonizedComparisonRow] = []
    n_suppressed = 0
    total_obs_valid = 0
    zero_baseline_count = 0

    for rec in aligned.iter_rows(named=True):
        gid = str(rec["out_geo_id"])
        n_f = float(rec["num_from"] or 0.0)
        d_f = float(rec["den_from"] or 0.0)
        n_t = float(rec["num_to"] or 0.0)
        d_t = float(rec["den_to"] or 0.0)
        total_obs_valid += round(d_f + d_t)

        sup_f, flags_f = evaluate_cell_quality(round(d_f), min_cell=min_cell)
        sup_t, flags_t = evaluate_cell_quality(round(d_t), min_cell=min_cell)
        suppressed = sup_f or sup_t
        merged_flags = list(dict.fromkeys([*flags_f, *flags_t]))
        if suppressed:
            n_suppressed += 1
            rows.append(
                HarmonizedComparisonRow(
                    geo_id=gid,
                    suppressed=True,
                    quality_flags=[QualityFlag.SUPPRESSED],
                )
            )
            continue

        val_f = (n_f / d_f) if d_f > 0.0 else None
        val_t = (n_t / d_t) if d_t > 0.0 else None
        delta_abs = (val_t - val_f) if (val_f is not None and val_t is not None) else None
        delta_pp = (
            (delta_abs * 100.0) if (delta_abs is not None and is_proportion) else None
        )

        cagr: float | None = None
        if val_f is not None and val_t is not None and val_f > 0.0 and val_t > 0.0:
            cagr = (val_t / val_f) ** (1.0 / years_elapsed) - 1.0
        elif val_f is not None and val_f == 0.0:
            zero_baseline_count += 1

        rows.append(
            HarmonizedComparisonRow(
                geo_id=gid,
                num_from=n_f,
                den_from=d_f,
                value_from=val_f,
                num_to=n_t,
                den_to=d_t,
                value_to=val_t,
                delta_abs=delta_abs,
                delta_pp=delta_pp,
                cagr=cagr,
                suppressed=False,
                quality_flags=merged_flags,
            )
        )

    if zero_baseline_count > 0:
        warnings.append(
            f"{zero_baseline_count} unidad(es) con valor base 0 omiten CAGR geométrico "
            "(división por cero)."
        )
    if n_suppressed > 0:
        warnings.append(
            f"{n_suppressed} unidad(es) suprimida(s) por secreto estadístico (den < {min_cell})."
        )

    harm_prov = HarmonizationProvenance(
        crosswalk_id=crosswalk_id,
        mode=mode,
        comparability=comparability,
    )
    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    methods = ["delta_abs", *(["delta_pp"] if is_proportion else []), "cagr_geometrico"]
    analysis_prov = AnalysisProvenance(
        release_id=release_id,
        catalog_version=catalog_version,
        dataset_id=from_dataset_id,
        comparison_dataset_id=to_dataset_id,
        metric_id=metric_id,
        metric_version=metric_version,
        geo_level=geo_level_out,
        territory_scope="pais:PER",
        source_table="metric_agregados",
        n_units=len(rows),
        n_units_suppressed=n_suppressed,
        n_observations_valid=total_obs_valid,
        n_excluded_or_missing=0,
        harmonization=harm_prov,
        statistical_methods=methods,
        warnings=warnings,
        citation=citation,
        execution_ms=max(0, elapsed_ms),
    )

    return IntercensalComparisonResult(
        crosswalk_id=crosswalk_id,
        from_dataset_id=from_dataset_id,
        to_dataset_id=to_dataset_id,
        metric_id=metric_id,
        mode=mode,
        comparability=comparability,
        years_elapsed=years_elapsed,
        harmonization=harm_prov,
        provenance=analysis_prov,
        rows=rows,
        warnings=warnings,
    )
