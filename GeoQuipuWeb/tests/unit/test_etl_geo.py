"""Pruebas unitarias e integración cartográfica (`IMPL-01 §2.4`)."""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import h3
import pandas as pd
import polars as pl
import pytest
from shapely.geometry import Polygon, box

from geoquipu_etl.cli import _run_build_geo
from geoquipu_etl.contracts import (
    DICCIONARIO_GEOGRAFICO_SCHEMA,
    ContractValidationError,
    validate_contract,
)
from geoquipu_etl.geo import build_geographies, normalize_search_name
from geoquipu_etl.sources import load_control_distritos

REPO_WEB_ROOT = Path(__file__).resolve().parents[2]
REAL_CARTO_DIR = REPO_WEB_ROOT / "data" / "raw" / "carto" / "gpkg"


def _write_carto_gpkg_fixture(carto_dir: Path) -> None:
    carto_dir.mkdir(parents=True, exist_ok=True)
    # Bowtie auto-intersecado para verificar reparación con make_valid
    bowtie_validable = Polygon(
        [(-70.95, -17.20), (-70.85, -17.10), (-70.95, -17.10), (-70.85, -17.20)]
    )

    dpto = gpd.GeoDataFrame(
        {
            "ccdd": ["01", "18"],
            "nombdep": ["AMAZONAS", "MOQUEGUA"],
            "fuente": ["INEI", "INEI"],
            "geometry": [box(-78.0, -6.5, -77.5, -6.0), box(-71.2, -17.3, -70.7, -16.9)],
        },
        crs="EPSG:4326",
    )
    prov = gpd.GeoDataFrame(
        {
            "ccdd": ["01", "18"],
            "ccpp": ["01", "01"],
            "nombprov": ["CHACHAPOYAS", "MARISCAL NIETO"],
            "fuente": ["INEI", "INEI"],
            "nombdep": ["AMAZONAS", "MOQUEGUA"],
            "geometry": [box(-78.0, -6.5, -77.5, -6.0), box(-71.2, -17.3, -70.7, -16.9)],
        },
        crs="EPSG:4326",
    )
    dist = gpd.GeoDataFrame(
        {
            "ccdd": ["01", "18"],
            "ccpp": ["01", "01"],
            "ccdi": ["01", "01"],
            "ubigeo": ["010101", "180101"],
            "nombdist": ["CHACHAPOYAS", "MOQUEGUA"],
            "fuente": ["INEI", "INEI"],
            "nombdep": ["AMAZONAS", "MOQUEGUA"],
            "nombprov": ["CHACHAPOYAS", "MARISCAL NIETO"],
            "geometry": [box(-78.0, -6.5, -77.5, -6.0), bowtie_validable],
        },
        crs="EPSG:4326",
    )
    dpto.to_file(carto_dir / "DEPARTAMENTO.gpkg", layer="DEPARTAMENTO", driver="GPKG")
    prov.to_file(carto_dir / "PROVINCIA.gpkg", layer="PROVINCIA", driver="GPKG")
    dist.to_file(carto_dir / "DISTRITO.gpkg", layer="DISTRITO", driver="GPKG")


def test_normalize_search_name() -> None:
    assert normalize_search_name("  Mariscal   Nieto - Perú ") == "mariscal nieto - peru"
    assert normalize_search_name("Sánchez Carrión") == "sanchez carrion"


def test_build_geographies_fixture_repairs_invalid_and_computes_h3(tmp_path: Path) -> None:
    carto_dir = tmp_path / "gpkg"
    out_dir = tmp_path / "staging" / "censo_2017" / "geo"
    _write_carto_gpkg_fixture(carto_dir)

    ctrl = pl.DataFrame(
        {
            "dataset_id": ["censo_2017", "censo_2017"],
            "geo_level": ["distrito", "distrito"],
            "ubigeo_inei": ["010101", "180101"],
            "nombre": ["Chachapoyas", "Moquegua"],
            "viviendas_empadronadas": [10, 20],
            "hogares": [10, 20],
            "poblacion_censada": [30, 60],
            "fuente": ["test", "test"],
        }
    )

    res = build_geographies(
        "censo_2017",
        carto_dir=carto_dir,
        output_dir=out_dir,
        control_distritos=ctrl,
        require_complete_coverage=True,
    )
    assert res.invalid_geometries == 0
    assert res.empty_geometries == 0
    assert res.matched_districts == 2
    assert res.pais_units == 1
    assert res.departamento_units == 2
    assert res.provincia_units == 2
    assert res.distrito_units == 2

    dict_df = pl.read_parquet(res.diccionario_path)
    validated = validate_contract(dict_df, DICCIONARIO_GEOGRAFICO_SCHEMA, label="dict_geo_fixture")
    moq = validated.filter(pl.col("geo_id") == "dist:180101").to_dicts()[0]
    assert moq["area_km2"] > 0
    assert len(moq["bbox"]) == 4
    assert h3.is_valid_cell(moq["h3_r7"])

    gdf = gpd.read_parquet(res.geoparquet_path)
    assert gdf.crs is not None and gdf.crs.to_epsg() == 4326
    assert bool(gdf.geometry.is_valid.all())

    # Cobertura estricta falla si hay un distrito en control sin polígono
    ctrl_missing = pl.concat(
        [
            ctrl,
            pl.DataFrame(
                {
                    "dataset_id": ["censo_2017"],
                    "geo_level": ["distrito"],
                    "ubigeo_inei": ["180199"],
                    "nombre": ["Distrito Inexistente"],
                    "viviendas_empadronadas": [1],
                    "hogares": [1],
                    "poblacion_censada": [2],
                    "fuente": ["test"],
                }
            ),
        ]
    )
    with pytest.raises(ContractValidationError, match="180199"):
        build_geographies(
            "censo_2017",
            carto_dir=carto_dir,
            output_dir=tmp_path / "fail_geo",
            control_distritos=ctrl_missing,
            require_complete_coverage=True,
        )


@pytest.mark.skipif(
    not (REAL_CARTO_DIR / "DISTRITO.gpkg").is_file(),
    reason="GeoPackages reales IDE-INEI no presentes en data/raw/carto/gpkg/",
)
def test_build_geographies_real_inei_moquegua_2017_and_2025(tmp_path: Path) -> None:
    res_17 = _run_build_geo(
        "censo_2017",
        ccdd="18",
        carto_dir=REAL_CARTO_DIR,
        staging_dir=tmp_path / "censo_2017",
        require_complete_coverage=True,
    )
    assert res_17["distrito_units"] == 20
    assert res_17["matched_districts"] == 20
    assert res_17["missing_polygons"] == []
    assert res_17["excluded_polygons"] == ["180107"]

    res_25 = _run_build_geo(
        "censo_2025",
        ccdd="18",
        carto_dir=REAL_CARTO_DIR,
        staging_dir=tmp_path / "censo_2025",
        require_complete_coverage=True,
    )
    assert res_25["distrito_units"] == 21
    assert res_25["matched_districts"] == 21
    assert res_25["missing_polygons"] == []
    assert res_25["excluded_polygons"] == []

    ctrl_17 = load_control_distritos("censo_2017", ccdd_filter="18")
    dict_17 = pl.read_parquet(res_17["diccionario_path"])
    assert set(ctrl_17["ubigeo_inei"].to_list()) == set(
        dict_17.filter(pl.col("geo_level") == "distrito")["ubigeo"].to_list()
    )
    assert isinstance(pd.DataFrame(dict_17.to_dicts()).shape, tuple)
