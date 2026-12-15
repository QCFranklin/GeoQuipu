"""Etapas geográficas, publicación y carga OLAP del pipeline ETL (`build-geo` → `run`)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import polars as pl

from geoquipu_core import get_settings
from geoquipu_etl.cli_stages_ingest import run_extract, run_transform
from geoquipu_etl.geo import (
    build_geographies,
    build_harmonization_artifacts,
    build_pmtiles_from_geoparquet,
    build_weights,
)
from geoquipu_etl.publish import (
    load_harmonization_to_clickhouse,
    load_release_to_clickhouse,
    publish_dataset_release,
    qa_release,
)
from geoquipu_etl.sources import load_control_distritos
from geoquipu_etl.transform import (
    build_aggregates,
    build_metric_aggregates_from_cuadros,
)


def run_build_geo(
    dataset_id: str,
    *,
    ccdd: str | None = None,
    carto_dir: Path | None = None,
    staging_dir: Path | None = None,
    require_complete_coverage: bool = False,
) -> dict[str, Any]:
    """Ejecuta `IMPL-01 §2.4`: cartografía INEI, SedonaDB/H3 y unidades geográficas."""
    settings = get_settings()
    gpkg_dir = carto_dir or (settings.geoquipu_data_dir / "raw" / "carto" / "gpkg")
    base_staging = staging_dir or (settings.geoquipu_data_dir / "staging" / dataset_id)

    ctrl_df: pl.DataFrame | None = None
    try:
        ctrl_df = load_control_distritos(dataset_id, ccdd_filter=ccdd)
    except FileNotFoundError:
        ctrl_df = None

    result = build_geographies(
        dataset_id,
        carto_dir=gpkg_dir,
        output_dir=base_staging / "geo",
        control_distritos=ctrl_df,
        ccdd_filter=ccdd,
        require_complete_coverage=require_complete_coverage,
    )
    return result.model_dump(mode="json")


def run_build_weights(
    dataset_id: str,
    *,
    staging_dir: Path | None = None,
    island_policy: Literal["knn1", "none"] = "knn1",
) -> dict[str, Any]:
    """Ejecuta `IMPL-01 §2.5`: matrices Queen (.gal) con política de islas `knn1`."""
    settings = get_settings()
    base_staging = staging_dir or (settings.geoquipu_data_dir / "staging" / dataset_id)
    result = build_weights(
        dataset_id,
        geoparquet_path=base_staging / "geo" / "unidades_geograficas.geoparquet",
        output_dir=base_staging / "weights",
        island_policy=island_policy,
    )
    return result.model_dump(mode="json")


def run_build_tiles(
    dataset_id: str,
    *,
    staging_dir: Path | None = None,
) -> dict[str, Any]:
    """Ejecuta `IMPL-01 §2.5`: FlatGeobuf → Tippecanoe → `<dataset_id>.pmtiles`."""
    settings = get_settings()
    base_staging = staging_dir or (settings.geoquipu_data_dir / "staging" / dataset_id)
    result = build_pmtiles_from_geoparquet(
        dataset_id,
        geoparquet_path=base_staging / "geo" / "unidades_geograficas.geoparquet",
        fgb_dir=base_staging / "tiles" / "fgb",
        pmtiles_path=base_staging / "tiles" / f"{dataset_id}.pmtiles",
    )
    return result.model_dump(mode="json")


def run_build_agg(
    dataset_id: str,
    *,
    ccdd: str | None = None,
    raw_dir: Path | None = None,
    staging_dir: Path | None = None,
) -> dict[str, Any]:
    """Ejecuta `IMPL-01 §2.6`: materialización de agregados básicos y cuadros oficiales."""
    settings = get_settings()
    base_staging = staging_dir or (settings.geoquipu_data_dir / "staging" / dataset_id)
    base_raw = raw_dir or (settings.geoquipu_data_dir / "raw" / dataset_id)
    result = build_aggregates(dataset_id, staging_dir=base_staging, ccdd_filter=ccdd)
    payload = result.model_dump(mode="json")

    if not (base_staging / "olap" / "viviendas.parquet").is_file():
        cuadros_dir = base_raw / "cuadros"
        candidates = (
            [cuadros_dir / f"cpv2025di_metricas_distrito_ccdd_{ccdd}.parquet"] if ccdd else []
        ) + [cuadros_dir / "cpv2025di_metricas_distrito.parquet"]
        cuadros_file = next((c for c in candidates if c.is_file()), None)
        if cuadros_file is not None:
            ctrl_df = load_control_distritos(dataset_id, ccdd_filter=ccdd)
            metric_agg_path = build_metric_aggregates_from_cuadros(
                dataset_id,
                cuadros_path=cuadros_file,
                control_distritos_df=ctrl_df,
                agg_dir=base_staging / "agg",
            )
            if metric_agg_path is not None:
                payload["metric_agregados_path"] = str(metric_agg_path)
                payload["metric_agregados_source"] = "official_cuadros"
    return payload


def run_publish(
    dataset_id: str,
    *,
    ccdd: str | None = None,
    release_id: str | None = None,
    staging_dir: Path | None = None,
    release_dir: Path | None = None,
) -> dict[str, Any]:
    """Ejecuta `IMPL-01 §2.6`: publicación inmutable en `data/release/<release_id>/`."""
    settings = get_settings()
    rel_id = release_id or settings.geoquipu_data_release
    base_staging = staging_dir or (settings.geoquipu_data_dir / "staging" / dataset_id)
    target_release = release_dir or (settings.geoquipu_data_dir / "release" / rel_id)
    manifest = publish_dataset_release(
        dataset_id,
        release_id=rel_id,
        staging_dir=base_staging,
        release_dir=target_release,
        ccdd_filter=ccdd,
    )
    return manifest.model_dump(mode="json")


def run_load_olap(
    dataset_id: str,
    *,
    release_dir: Path | None = None,
    database: str | None = None,
) -> dict[str, Any]:
    """Ejecuta `IMPL-01 §2.6`: carga en ClickHouse (`MergeTree` + `Dictionaries`)."""
    settings = get_settings()
    target_release = release_dir or settings.release_dir
    result = load_release_to_clickhouse(
        dataset_id,
        release_dir=target_release,
        database=database,
    )
    return result.model_dump(mode="json")


def run_harmonize(
    from_dataset_id: str,
    *,
    to_dataset_id: str = "censo_2025",
    crosswalk_id: str = "2017_2025",
    staging_dir: Path | None = None,
    release_dir: Path | None = None,
    normas_csv: Path | None = None,
    database: str | None = None,
    build_tiles: bool = True,
    skip_olap: bool = False,
) -> dict[str, Any]:
    """Ejecuta `IMPL-02 §2.4`: crosswalk territorial, GeoParquet/PMTiles y ClickHouse."""
    settings = get_settings()
    staging_root = staging_dir or (settings.geoquipu_data_dir / "staging")
    target_release = release_dir or settings.release_dir
    harm_res = build_harmonization_artifacts(
        from_dataset_id,
        to_dataset_id,
        crosswalk_id=crosswalk_id,
        staging_root=staging_root,
        release_dir=target_release,
        normas_csv=normas_csv,
        build_tiles=build_tiles,
    )
    output: dict[str, Any] = {"harmonization": harm_res.model_dump(mode="json")}
    if not skip_olap:
        olap_res = load_harmonization_to_clickhouse(
            crosswalk_id,
            crosswalk_parquet=harm_res.crosswalk_path,
            database=database,
        )
        output["olap"] = olap_res.model_dump(mode="json")
    return output


def run_qa_release(
    dataset_id: str,
    *,
    ccdd: str | None = None,
    release_dir: Path | None = None,
    check_clickhouse: bool = True,
    database: str | None = None,
) -> dict[str, Any]:
    """Ejecuta `IMPL-01 §2.6`: auditoría SHA-256 y cuadratura Parquet/ClickHouse."""
    settings = get_settings()
    target_release = release_dir or settings.release_dir
    report = qa_release(
        dataset_id,
        release_dir=target_release,
        ccdd_filter=ccdd,
        check_clickhouse=check_clickhouse,
        database=database,
    )
    return report.model_dump(mode="json")


def run_full_pipeline(
    dataset_id: str,
    *,
    ccdd: str | None = None,
    skip_olap: bool = False,
) -> dict[str, Any]:
    """Ejecuta de extremo a extremo la Etapa 1 (`extract` → `qa-release`) idempotente."""
    extract_res = run_extract(dataset_id, ccdd=ccdd)
    transform_res = run_transform(dataset_id, ccdd=ccdd)
    geo_res = run_build_geo(dataset_id, ccdd=ccdd)
    weights_res = run_build_weights(dataset_id)
    tiles_res = run_build_tiles(dataset_id)
    agg_res = run_build_agg(dataset_id, ccdd=ccdd)
    publish_res = run_publish(dataset_id, ccdd=ccdd)
    olap_res = None if skip_olap else run_load_olap(dataset_id)
    qa_res = run_qa_release(dataset_id, ccdd=ccdd, check_clickhouse=not skip_olap)
    return {
        "dataset_id": dataset_id,
        "ccdd": ccdd,
        "extract": extract_res,
        "transform": transform_res,
        "build_geo": geo_res,
        "build_weights": weights_res,
        "build_tiles": tiles_res,
        "build_agg": agg_res,
        "publish": publish_res["datasets"][dataset_id]["totals"],
        "load_olap": olap_res,
        "qa_release": qa_res,
    }
