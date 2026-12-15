"""Extracción de series agregadas oficiales INEI (`agregados_territoriales`) [SPEC-03]."""

from __future__ import annotations

import time
from typing import Any

import polars as pl

from geoquipu_api.deps import AppContainer
from geoquipu_core import (
    AnalysisPreconditionFailedError,
    AnalysisProvenance,
    DatasetNotFoundError,
    GeoLevel,
    evaluate_cell_quality,
    parse_geo_id,
)

_AGG_FIELD_MAP: dict[str, tuple[str, str]] = {
    "pob_censada": ("toFloat64(pob_censada)", "1.0"),
    "hogares": ("toFloat64(hogares)", "1.0"),
    "viviendas_empadronadas": ("toFloat64(viviendas_empadronadas)", "1.0"),
    "hogares_sobre_pob": ("toFloat64(hogares)", "toFloat64(pob_censada)"),
    "viviendas_sobre_pob": ("toFloat64(viviendas_empadronadas)", "toFloat64(pob_censada)"),
}


def _apply_parent_filter_clickhouse(
    parent_geo_id: str | None,
    geo_level: GeoLevel,
    where_clauses: list[str],
    params: dict[str, Any],
) -> None:
    if parent_geo_id is None:
        return
    parsed_parent = parse_geo_id(parent_geo_id)
    if parsed_parent.geo_level == GeoLevel.PAIS:
        return
    if parsed_parent.geo_level == geo_level:
        where_clauses.append("geo_id = {parent_geo_id:String}")
        params["parent_geo_id"] = parent_geo_id
    elif parsed_parent.geo_level == GeoLevel.DEPARTAMENTO and geo_level == GeoLevel.DISTRITO:
        where_clauses.append("startsWith(geo_id, {dist_prefix:String})")
        params["dist_prefix"] = f"dist:{parsed_parent.code}"
    else:
        where_clauses.append("parent_geo_id = {parent_geo_id:String}")
        params["parent_geo_id"] = parent_geo_id


def _apply_parent_filter_polars(
    df: pl.DataFrame,
    parent_geo_id: str | None,
    geo_level: GeoLevel,
) -> pl.DataFrame:
    if parent_geo_id is None:
        return df
    parsed_parent = parse_geo_id(parent_geo_id)
    if parsed_parent.geo_level == GeoLevel.PAIS:
        return df
    if parsed_parent.geo_level == geo_level:
        return df.filter(pl.col("geo_id") == parent_geo_id)
    if parsed_parent.geo_level == GeoLevel.DEPARTAMENTO and geo_level == GeoLevel.DISTRITO:
        return df.filter(pl.col("geo_id").str.starts_with(f"dist:{parsed_parent.code}"))
    return df.filter(pl.col("parent_geo_id") == parent_geo_id)


def fetch_official_aggregate_series(
    container: AppContainer,
    *,
    dataset_id: str,
    geo_level: GeoLevel,
    agg_field: str,
    parent_geo_id: str | None = None,
) -> tuple[list[dict[str, Any]], AnalysisProvenance]:
    """Extrae una serie territorial desde `agregados_territoriales` oficiales INEI."""
    t0 = time.perf_counter()
    if dataset_id not in container.catalog.censuses:
        raise DatasetNotFoundError(f"Operativo no encontrado: `{dataset_id}`.")
    census = container.catalog.censuses[dataset_id]
    if agg_field not in _AGG_FIELD_MAP:
        raise AnalysisPreconditionFailedError(
            f"Campo agregado oficial no soportado: `{agg_field}`."
        )

    raw_rows: list[dict[str, Any]] = []
    if container.clickhouse_client is not None:
        where_clauses = [
            "dataset_id = {dataset_id:String}",
            "geo_level = {geo_level:String}",
        ]
        params: dict[str, Any] = {
            "dataset_id": dataset_id,
            "geo_level": geo_level.value,
        }
        _apply_parent_filter_clickhouse(parent_geo_id, geo_level, where_clauses, params)
        num_expr, den_expr = _AGG_FIELD_MAP[agg_field]
        sql = (
            f"SELECT geo_id, parent_geo_id, {num_expr} AS num_val, {den_expr} AS den_val "
            f"FROM agregados_territoriales WHERE {' AND '.join(where_clauses)} ORDER BY geo_id"
        )
        res = container.clickhouse_client.query(sql, parameters=params)
        for geo_id, p_id, num_val, den_val in res.result_rows:
            raw_rows.append(
                {
                    "geo_id": str(geo_id),
                    "parent_geo_id": str(p_id) if p_id is not None else None,
                    "num": float(num_val or 0.0),
                    "den": float(den_val or 0.0),
                }
            )
    else:
        agg_path = (
            container.release_dir
            / dataset_id
            / "agg"
            / f"agregados_{geo_level.value}.parquet"
        )
        if not agg_path.is_file():
            raise AnalysisPreconditionFailedError(
                f"No existe fuente de agregados para `{dataset_id}` nivel `{geo_level.value}`."
            )
        df = _apply_parent_filter_polars(pl.read_parquet(agg_path), parent_geo_id, geo_level)
        for rec in df.sort("geo_id").iter_rows(named=True):
            if agg_field == "hogares_sobre_pob":
                num_v, den_v = float(rec["hogares"] or 0.0), float(rec["pob_censada"] or 0.0)
            elif agg_field == "viviendas_sobre_pob":
                num_v = float(rec["viviendas_empadronadas"] or 0.0)
                den_v = float(rec["pob_censada"] or 0.0)
            else:
                num_v, den_v = float(rec[agg_field] or 0.0), 1.0
            parent_val = rec.get("parent_geo_id")
            raw_rows.append(
                {
                    "geo_id": str(rec["geo_id"]),
                    "parent_geo_id": str(parent_val) if parent_val else None,
                    "num": num_v,
                    "den": den_v,
                }
            )

    min_cell = container.settings.geoquipu_min_cell
    output_rows: list[dict[str, Any]] = []
    n_suppressed = 0
    for rec in raw_rows:
        gid = str(rec["geo_id"])
        entry = container.territory_index.get(dataset_id, gid)
        num_val = float(rec["num"])
        den_val = float(rec["den"])
        if agg_field in {"hogares_sobre_pob", "viviendas_sobre_pob"}:
            suppressed, flags = evaluate_cell_quality(int(den_val), min_cell=min_cell)
        else:
            suppressed, flags = evaluate_cell_quality(int(num_val), min_cell=min_cell)
        if suppressed:
            n_suppressed += 1
        value = (num_val / den_val) if (not suppressed and den_val > 0.0) else None
        output_rows.append(
            {
                "geo_id": gid,
                "parent_geo_id": rec["parent_geo_id"],
                "nombre": entry.nombre if entry else None,
                "num": None if suppressed else num_val,
                "den": None if suppressed else (den_val if agg_field.endswith("_pob") else num_val),
                "value": value,
                "suppressed": suppressed,
                "quality_flags": [f.value for f in flags],
            }
        )

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    provenance = AnalysisProvenance(
        release_id=container.settings.geoquipu_data_release,
        catalog_version=container.catalog.catalog_version,
        dataset_id=dataset_id,
        metric_id=f"oficial_{agg_field}",
        metric_version=1,
        geo_level=geo_level.value,
        territory_scope=parent_geo_id or "pais:PER",
        source_table="agregados_territoriales",
        n_units=len(output_rows),
        n_units_suppressed=n_suppressed,
        n_observations_valid=sum(1 for r in output_rows if not r["suppressed"]),
        n_excluded_or_missing=0,
        statistical_methods=["agregado_oficial_inei"],
        warnings=[],
        citation=census.citacion,
        execution_ms=max(0, elapsed_ms),
    )
    return output_rows, provenance
