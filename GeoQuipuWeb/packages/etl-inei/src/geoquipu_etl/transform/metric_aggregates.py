"""Materialización de `metric_agregados.parquet` desde microdatos o cuadros oficiales."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import polars as pl


def rollup_district_aggregates(
    dist_rows: list[Any],
    lvl: Any,
) -> list[tuple[str, str | None, float, float, int]]:
    """Agrega conteos aditivos exactos desde `distrito` hacia `provincia`/`departamento`/`pais`."""
    from geoquipu_core import GeoLevel

    if lvl == GeoLevel.DISTRITO:
        return [
            (r.geo_id, r.parent_geo_id, float(r.num), float(r.den), int(r.n_excluded))
            for r in dist_rows
        ]

    buckets: dict[tuple[str, str | None], list[float | int]] = {}
    for row in dist_rows:
        code = row.geo_id.split(":", 1)[1]
        if lvl == GeoLevel.PROVINCIA:
            key = (f"prov:{code[:4]}", f"dpto:{code[:2]}")
        elif lvl == GeoLevel.DEPARTAMENTO:
            key = (f"dpto:{code[:2]}", "pais:PER")
        elif lvl == GeoLevel.PAIS:
            key = ("pais:PER", None)
        else:
            raise ValueError(f"Nivel no soportado para rollup: {lvl}")
        acc = buckets.get(key)
        if acc is None:
            buckets[key] = [float(row.num), float(row.den), int(row.n_excluded)]
        else:
            acc[0] = float(acc[0]) + float(row.num)
            acc[1] = float(acc[1]) + float(row.den)
            acc[2] = int(acc[2]) + int(row.n_excluded)

    return [
        (geo_id, parent_geo_id, float(vals[0]), float(vals[1]), int(vals[2]))
        for (geo_id, parent_geo_id), vals in sorted(buckets.items(), key=lambda kv: kv[0][0])
    ]


def build_metric_aggregates(
    dataset_id: str,
    *,
    olap_dir: Path,
    agg_dir: Path,
    metric_ids: list[str] | None = None,
    source_mode: str = "microdata",
) -> Path | None:
    """Materializa `metric_agregados.parquet` compilando métricas con `geoquipu-semantic`."""
    import duckdb

    from geoquipu_core import GeoLevel
    from geoquipu_semantic import execute_raw_aggregates_duckdb, load_catalog

    required_tables = ("viviendas", "hogares_flat", "personas_flat")
    if not all((olap_dir / f"{tbl}.parquet").is_file() for tbl in required_tables):
        return None

    catalog = load_catalog()
    census = catalog.get_census(dataset_id)
    if census is None:
        return None

    selected_metrics = [
        m
        for m in catalog.metrics.values()
        if (metric_ids is None or m.metric_id in metric_ids)
        and (m.datasets.get(dataset_id) is not None and m.datasets[dataset_id].disponible)
    ]
    if not selected_metrics:
        return None

    target_levels = (
        GeoLevel.PAIS,
        GeoLevel.DEPARTAMENTO,
        GeoLevel.PROVINCIA,
        GeoLevel.DISTRITO,
    )

    conn = duckdb.connect(":memory:")
    try:
        conn.execute("PRAGMA memory_limit='2GB'")
        conn.execute("PRAGMA preserve_insertion_order=false")
        for tbl in required_tables:
            pq_path = (olap_dir / f"{tbl}.parquet").resolve().as_posix().replace("'", "''")
            conn.execute(f"CREATE OR REPLACE VIEW {tbl} AS SELECT * FROM read_parquet('{pq_path}')")

        records: list[dict[str, object]] = []
        for metric in selected_metrics:
            avail = metric.datasets[dataset_id]
            allowed_levels = avail.niveles_habilitados or census.niveles_geograficos

            dist_rows: list[Any] | None = None
            can_rollup = False
            if GeoLevel.DISTRITO in allowed_levels:
                dist_rows = execute_raw_aggregates_duckdb(
                    catalog,
                    conn,
                    dataset_id,
                    metric.metric_id,
                    GeoLevel.DISTRITO,
                    mode="microdata",
                )
                can_rollup = bool(dist_rows) and all(
                    r.geo_id.startswith("dist:") and len(r.geo_id) == 11 for r in dist_rows
                )

            for lvl in target_levels:
                if lvl not in allowed_levels:
                    continue
                if can_rollup and dist_rows is not None:
                    level_tuples = rollup_district_aggregates(dist_rows, lvl)
                else:
                    raw_rows = execute_raw_aggregates_duckdb(
                        catalog,
                        conn,
                        dataset_id,
                        metric.metric_id,
                        lvl,
                        mode="microdata",
                    )
                    level_tuples = [
                        (r.geo_id, r.parent_geo_id, r.num, r.den, r.n_excluded) for r in raw_rows
                    ]

                for geo_id, parent_geo_id, num, den, n_excluded in level_tuples:
                    records.append(
                        {
                            "dataset_id": dataset_id,
                            "metric_id": metric.metric_id,
                            "geo_level": lvl.value,
                            "geo_id": geo_id,
                            "parent_geo_id": parent_geo_id,
                            "num": num,
                            "den": den,
                            "n_excluded": n_excluded,
                            "source_mode": source_mode,
                        }
                    )
    finally:
        conn.close()

    agg_dir.mkdir(parents=True, exist_ok=True)
    out_path = agg_dir / "metric_agregados.parquet"
    schema = {
        "dataset_id": pl.String,
        "metric_id": pl.String,
        "geo_level": pl.String,
        "geo_id": pl.String,
        "parent_geo_id": pl.String,
        "num": pl.Float64,
        "den": pl.Float64,
        "n_excluded": pl.Int64,
        "source_mode": pl.String,
    }
    pl.DataFrame(records, schema=schema).write_parquet(
        out_path, compression="zstd", compression_level=6
    )
    return out_path


def build_metric_aggregates_from_cuadros(
    dataset_id: str,
    *,
    cuadros_path: Path,
    control_distritos_df: pl.DataFrame,
    agg_dir: Path,
    metric_ids: list[str] | None = None,
    source_mode: str = "official_cuadros",
) -> Path | None:
    """Materializa `metric_agregados.parquet` desde cuadros distritales oficiales."""
    from geoquipu_core import GeoLevel
    from geoquipu_semantic import RawAggregateRow, load_catalog

    if not cuadros_path.is_file():
        return None

    catalog = load_catalog()
    census = catalog.get_census(dataset_id)
    if census is None:
        return None

    cuadros_df = pl.read_parquet(cuadros_path)
    if cuadros_df.height == 0:
        return None

    ctrl_lookup: dict[str, dict[str, int]] = {
        str(row["ubigeo_inei"]): {
            "vivienda": int(row["viviendas_empadronadas"]),
            "hogar": int(row["hogares"]),
            "persona": int(row["poblacion_censada"]),
        }
        for row in control_distritos_df.select(
            ["ubigeo_inei", "viviendas_empadronadas", "hogares", "poblacion_censada"]
        ).iter_rows(named=True)
    }

    selected_metrics = [
        m
        for m in catalog.metrics.values()
        if (metric_ids is None or m.metric_id in metric_ids)
        and (m.datasets.get(dataset_id) is not None and m.datasets[dataset_id].disponible)
    ]
    if not selected_metrics:
        return None

    target_levels = (
        GeoLevel.PAIS,
        GeoLevel.DEPARTAMENTO,
        GeoLevel.PROVINCIA,
        GeoLevel.DISTRITO,
    )

    by_metric: dict[str, list[RawAggregateRow]] = {}
    for metric in selected_metrics:
        ent_key = metric.entity.value
        sub = cuadros_df.filter(pl.col("metric_id") == metric.metric_id).sort("ubigeo")
        dist_rows: list[RawAggregateRow] = []
        for row in sub.iter_rows(named=True):
            ubigeo = str(row["ubigeo"])
            num_val = float(row["num"] or 0.0)
            den_val = float(row["den"] or 0.0)
            tot_ent = (ctrl_lookup.get(ubigeo) or {}).get(ent_key, 0)
            n_excl = max(0, tot_ent - round(den_val)) if tot_ent > 0 else 0
            dist_rows.append(
                RawAggregateRow(
                    geo_id=f"dist:{ubigeo}",
                    parent_geo_id=f"prov:{ubigeo[:4]}",
                    num=num_val,
                    den=den_val,
                    n_excluded=n_excl,
                )
            )
        if dist_rows:
            by_metric[metric.metric_id] = dist_rows

    if not by_metric:
        return None

    records: list[dict[str, object]] = []
    for metric in selected_metrics:
        metric_dist_rows = by_metric.get(metric.metric_id)
        if not metric_dist_rows:
            continue
        avail = metric.datasets[dataset_id]
        allowed_levels = avail.niveles_habilitados or census.niveles_geograficos
        for lvl in target_levels:
            if lvl not in allowed_levels:
                continue
            for geo_id, parent_geo_id, num, den, n_excluded in rollup_district_aggregates(
                metric_dist_rows, lvl
            ):
                records.append(
                    {
                        "dataset_id": dataset_id,
                        "metric_id": metric.metric_id,
                        "geo_level": lvl.value,
                        "geo_id": geo_id,
                        "parent_geo_id": parent_geo_id,
                        "num": num,
                        "den": den,
                        "n_excluded": n_excluded,
                        "source_mode": source_mode,
                    }
                )

    agg_dir.mkdir(parents=True, exist_ok=True)
    out_path = agg_dir / "metric_agregados.parquet"
    schema = {
        "dataset_id": pl.String,
        "metric_id": pl.String,
        "geo_level": pl.String,
        "geo_id": pl.String,
        "parent_geo_id": pl.String,
        "num": pl.Float64,
        "den": pl.Float64,
        "n_excluded": pl.Int64,
        "source_mode": pl.String,
    }
    pl.DataFrame(records, schema=schema).write_parquet(
        out_path, compression="zstd", compression_level=6
    )
    return out_path
