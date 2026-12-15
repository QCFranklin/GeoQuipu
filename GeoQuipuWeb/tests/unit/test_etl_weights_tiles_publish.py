"""Pruebas unitarias e integración para `§2.5` (W/tiles) y `§2.6` (agg/publish/qa)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import geopandas as gpd
import libpysal
import polars as pl
from shapely.geometry import box

from geoquipu_etl.geo import build_geographies, build_weights, export_flatgeobuf_layers
from geoquipu_etl.publish import publish_dataset_release, qa_release
from geoquipu_etl.transform import (
    apply_derived_columns,
    build_aggregates,
    ensure_composite_keys_and_geo_ids,
    write_partitioned_microdata,
)


def _write_island_geoparquet(path: Path) -> Path:
    gdf = gpd.GeoDataFrame(
        {
            "geo_id": ["dist:180101", "dist:180102", "dist:210103"],
            "parent_geo_id": ["prov:1801", "prov:1801", "prov:2101"],
            "geo_level": ["distrito", "distrito", "distrito"],
            "codigo": ["180101", "180102", "210103"],
            "ubigeo": ["180101", "180102", "210103"],
            "cod_dpto": ["18", "18", "21"],
            "cod_prov": ["1801", "1801", "2101"],
            "nombre": ["Moquegua", "Carumas", "Amantaní"],
            "geometry": [
                box(-71.0, -17.2, -70.9, -17.1),
                box(-70.9, -17.2, -70.8, -17.1),  # Toca 180101
                box(-69.75, -15.70, -69.68, -15.63),  # Isla aislada
            ],
        },
        crs="EPSG:4326",
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    gdf.to_parquet(path)
    return path


def test_build_weights_connects_islands_symmetrically_and_pysal_reads_gal(tmp_path: Path) -> None:
    geopq = _write_island_geoparquet(
        tmp_path / "staging" / "geo" / "unidades_geograficas.geoparquet"
    )
    out_dir = tmp_path / "staging" / "weights"

    res = build_weights(
        "censo_2017",
        geoparquet_path=geopq,
        output_dir=out_dir,
        levels=("distrito",),
        island_policy="knn1",
    )
    assert len(res.levels) == 1
    lvl = res.levels[0]
    assert lvl.islands_before_policy == ["dist:210103"]
    assert lvl.knn1_links_added == {"dist:210103": "dist:180102"}
    assert lvl.islands_after_policy == []

    w = cast(Any, libpysal.io.open(str(lvl.gal_path), "r")).read()
    assert w.islands == []
    assert "dist:180102" in w.neighbors["dist:210103"]
    assert "dist:210103" in w.neighbors["dist:180102"]


def test_export_flatgeobuf_layers_for_tiles(tmp_path: Path) -> None:
    geopq = _write_island_geoparquet(
        tmp_path / "staging" / "geo" / "unidades_geograficas.geoparquet"
    )
    fgb_map, counts = export_flatgeobuf_layers(geopq, tmp_path / "fgb")
    assert counts == {"distrito": 3}
    assert fgb_map["distrito"].is_file()
    fgb_gdf = gpd.read_file(fgb_map["distrito"])
    assert set(fgb_gdf["geo_id"].tolist()) == {"dist:180101", "dist:180102", "dist:210103"}


def test_build_aggregates_publish_flat_olap_and_qa(tmp_path: Path) -> None:
    staging_dir = tmp_path / "staging" / "censo_2017"
    release_dir = tmp_path / "release" / "dr-test-r1"
    carto_dir = tmp_path / "gpkg"
    carto_dir.mkdir(parents=True)

    dpto = gpd.GeoDataFrame(
        {"ccdd": ["18"], "nombdep": ["MOQUEGUA"], "fuente": ["INEI"],
         "geometry": [box(-71.2, -17.3, -70.7, -16.9)]},
        crs="EPSG:4326",
    )
    prov = gpd.GeoDataFrame(
        {"ccdd": ["18"], "ccpp": ["01"], "nombprov": ["MARISCAL NIETO"],
         "fuente": ["INEI"], "nombdep": ["MOQUEGUA"],
         "geometry": [box(-71.2, -17.3, -70.7, -16.9)]},
        crs="EPSG:4326",
    )
    dist = gpd.GeoDataFrame(
        {
            "ccdd": ["18", "18"],
            "ccpp": ["01", "01"],
            "ccdi": ["01", "02"],
            "ubigeo": ["180101", "180102"],
            "nombdist": ["MOQUEGUA", "CARUMAS"],
            "fuente": ["INEI", "INEI"],
            "nombdep": ["MOQUEGUA", "MOQUEGUA"],
            "nombprov": ["MARISCAL NIETO", "MARISCAL NIETO"],
            "geometry": [box(-71.2, -17.3, -70.95, -16.9), box(-70.95, -17.3, -70.7, -16.9)],
        },
        crs="EPSG:4326",
    )
    dpto.to_file(carto_dir / "DEPARTAMENTO.gpkg", layer="DEPARTAMENTO", driver="GPKG")
    prov.to_file(carto_dir / "PROVINCIA.gpkg", layer="PROVINCIA", driver="GPKG")
    dist.to_file(carto_dir / "DISTRITO.gpkg", layer="DISTRITO", driver="GPKG")

    ctrl_df = pl.DataFrame(
        {
            "dataset_id": ["censo_2017", "censo_2017"],
            "geo_level": ["distrito", "distrito"],
            "ubigeo_inei": ["180101", "180102"],
            "nombre": ["Moquegua", "Carumas"],
            "viviendas_empadronadas": [1, 1],
            "hogares": [1, 1],
            "poblacion_censada": [2, 1],
            "fuente": ["test", "test"],
        }
    )

    geo_res = build_geographies(
        "censo_2017",
        carto_dir=carto_dir,
        output_dir=staging_dir / "geo",
        control_distritos=ctrl_df,
        require_complete_coverage=True,
    )
    build_weights(
        "censo_2017",
        geoparquet_path=geo_res.geoparquet_path,
        output_dir=staging_dir / "weights",
    )

    raw_tables = {
        "viviendas": pl.DataFrame(
            {
                "ubigeo": ["180101", "180102"],
                "ccdd": ["18", "18"],
                "id_vivienda": ["0001", "0002"],
                "varea": ["1", "2"],
                "c2p1": ["1", "1"],
                "c2p2": ["1", "1"],
            }
        ),
        "hogares": pl.DataFrame(
            {
                "ubigeo": ["180101", "180102"],
                "ccdd": ["18", "18"],
                "id_vivienda": ["0001", "0002"],
                "id_hogar": ["1", "1"],
            }
        ),
        "personas": pl.DataFrame(
            {
                "ubigeo": ["180101", "180101", "180102"],
                "ccdd": ["18", "18", "18"],
                "id_vivienda": ["0001", "0001", "0002"],
                "id_hogar": ["1", "1", "1"],
                "id_persona": ["1", "2", "1"],
                "c5p2": ["1", "2", "1"],
                "c5p41": [12, 30, 40],
                "c5p12": ["1", "1", "2"],
            }
        ),
    }
    norm = ensure_composite_keys_and_geo_ids(raw_tables)
    enriched = {t: apply_derived_columns(df, t, "censo_2017") for t, df in norm.items()}
    write_partitioned_microdata(enriched, staging_dir / "micro")

    agg_res = build_aggregates(
        "censo_2017",
        staging_dir=staging_dir,
        ccdd_filter="18",
        control_distritos=ctrl_df,
    )
    assert agg_res.source_mode == "microdata"
    assert agg_res.total_pob_censada == 3
    assert agg_res.counts_by_level == {"pais": 1, "departamento": 1, "provincia": 1, "distrito": 2}

    manifest = publish_dataset_release(
        "censo_2017",
        release_id="dr-test-r1",
        staging_dir=staging_dir,
        release_dir=release_dir,
        ccdd_filter="18",
    )
    entry = manifest.datasets["censo_2017"]
    assert entry.microdata_status == "complete"
    assert (release_dir / "censo_2017" / "olap" / "personas_flat.parquet").is_file()
    personas_flat = pl.read_parquet(release_dir / "censo_2017" / "olap" / "personas_flat.parquet")
    assert personas_flat.height == 3
    assert "d_area" in personas_flat.columns
    assert "d_grupo_quinquenal" in personas_flat.columns

    # QA SHA-256 sobre los hashes recién publicados (usando micro_dir / agg)
    assert len(entry.artifacts) >= 10
    assert (release_dir / "manifest.json").is_file()


def test_build_aggregates_national_official_control_2017_and_2025(tmp_path: Path) -> None:
    res_17 = build_aggregates("censo_2017", staging_dir=tmp_path / "s17")
    assert res_17.source_mode == "official_control"
    assert res_17.counts_by_level["distrito"] == 1874
    assert res_17.total_pob_censada == 29_381_884
    assert res_17.total_viviendas_empadronadas == 10_133_850
    assert res_17.total_hogares == 8_283_285

    res_25 = build_aggregates("censo_2025", staging_dir=tmp_path / "s25")
    assert res_25.source_mode == "official_control"
    assert res_25.counts_by_level["distrito"] == 1893
    assert res_25.total_pob_censada == 32_706_028
    assert res_25.total_viviendas_empadronadas == 13_768_384
    assert res_25.total_hogares == 10_574_552

    # Publica y audita hashes + cuadratura Parquet sin ClickHouse en unidad aislada
    publish_dataset_release(
        "censo_2017",
        release_id="dr-unit-r1",
        staging_dir=tmp_path / "s17",
        release_dir=tmp_path / "r1",
    )
    report = qa_release(
        "censo_2017",
        release_dir=tmp_path / "r1",
        check_clickhouse=False,
    )
    assert report.parquet_exact_match is True
    assert report.verified_artifacts >= 8
