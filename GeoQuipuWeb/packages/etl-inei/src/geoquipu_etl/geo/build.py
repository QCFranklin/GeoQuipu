"""Cartografía INEI → `unidades_geograficas.geoparquet` y `diccionario_geografico.parquet`."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, cast

import geopandas as gpd
import h3
import pandas as pd
import polars as pl
import pyogrio
from pydantic import BaseModel, Field
from shapely import wkb
from shapely.geometry.base import BaseGeometry

from geoquipu_etl.contracts import (
    DICCIONARIO_GEOGRAFICO_SCHEMA,
    ContractValidationError,
    validate_contract,
)
from geoquipu_etl.geo.measures import (
    _ensure_valid_4326,
    infer_region_natural,
    measure_with_sedonadb,
    measure_with_shapely,
    normalize_search_name,
    sedonadb_available,
)


class GeoBuildResult(BaseModel):
    """Resultado verificable de la construcción cartográfica (`IMPL-01 §2.4`)."""

    dataset_id: str
    engine: str
    ccdd_filter: str | None = None
    total_units: int
    pais_units: int
    departamento_units: int
    provincia_units: int
    distrito_units: int
    invalid_geometries: int
    empty_geometries: int
    matched_districts: int
    missing_polygons: list[str] = Field(default_factory=list)
    excluded_polygons: list[str] = Field(default_factory=list)
    geoparquet_path: Path
    diccionario_path: Path


def _read_gpkg(gpkg_path: Path) -> gpd.GeoDataFrame:
    if not gpkg_path.is_file():
        raise FileNotFoundError(f"No existe GeoPackage oficial INEI: {gpkg_path}")
    gdf = cast(gpd.GeoDataFrame, pyogrio.read_dataframe(gpkg_path))
    gdf.columns = [str(c).strip().lower() for c in gdf.columns]
    if gdf.crs is None:
        gdf = gdf.set_crs("EPSG:4326")
    elif str(gdf.crs).upper() != "EPSG:4326":
        gdf = gdf.to_crs("EPSG:4326")
    return gdf


def _split_lima_2025_attrs(dist_gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Adapta código de Lima `15` a `27` (Lima Metropolitana) y `26` (Región Lima) para CPV 2025."""
    df = dist_gdf.copy()
    is_lima_metro = (df["ccdd"] == "15") & (df["ccpp"] == "01")
    is_lima_reg = (df["ccdd"] == "15") & (df["ccpp"] != "01")
    df.loc[is_lima_metro, "ccdd"] = "27"
    df.loc[is_lima_metro, "nombdep"] = "LIMA METROPOLITANA"
    df.loc[is_lima_reg, "ccdd"] = "26"
    df.loc[is_lima_reg, "nombdep"] = "REGIÓN LIMA"
    df["ubigeo"] = df["ccdd"] + df["ccpp"] + df["ccdi"]
    return cast(gpd.GeoDataFrame, df)


def _apply_control_filter(
    dist_gdf: gpd.GeoDataFrame,
    control_distritos: pl.DataFrame | None,
) -> tuple[gpd.GeoDataFrame, int, list[str], list[str]]:
    if control_distritos is None:
        return dist_gdf, len(dist_gdf), [], []

    expected_codes = set(control_distritos["ubigeo_inei"].to_list())
    actual_codes = set(dist_gdf["ubigeo"].astype(str).tolist())
    missing = sorted(expected_codes - actual_codes)
    excluded = sorted(actual_codes - expected_codes)
    mask = dist_gdf["ubigeo"].astype(str).isin(list(expected_codes))
    filtered = gpd.GeoDataFrame(dist_gdf.loc[mask].copy(), geometry="geometry", crs=dist_gdf.crs)
    matched = len(set(filtered["ubigeo"].astype(str).tolist()))
    return filtered, matched, missing, excluded


def _build_prov_and_dpto_frames(
    dpto_gdf: gpd.GeoDataFrame,
    prov_gdf: gpd.GeoDataFrame,
    dist_gdf: gpd.GeoDataFrame,
    *,
    dataset_id: str,
) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    """Construye capas `departamento` y `provincia`, manejando escisión Lima 2025 si aplica."""
    if dataset_id != "censo_2025":
        return dpto_gdf, prov_gdf

    prov_adj = prov_gdf.copy()
    is_metro = (prov_adj["ccdd"] == "15") & (prov_adj["ccpp"] == "01")
    is_reg = (prov_adj["ccdd"] == "15") & (prov_adj["ccpp"] != "01")
    prov_adj.loc[is_metro, "ccdd"] = "27"
    prov_adj.loc[is_metro, "nombdep"] = "LIMA METROPOLITANA"
    prov_adj.loc[is_reg, "ccdd"] = "26"
    prov_adj.loc[is_reg, "nombdep"] = "REGIÓN LIMA"
    prov_out = gpd.GeoDataFrame(prov_adj, geometry="geometry", crs="EPSG:4326")

    dpto_adj = gpd.GeoDataFrame(
        dpto_gdf.loc[dpto_gdf["ccdd"] != "15", ["ccdd", "nombdep", "fuente", "geometry"]].copy(),
        geometry="geometry",
        crs="EPSG:4326",
    )
    lima_mask = dist_gdf["ccdd"].isin(["26", "27"])
    lima_parts = gpd.GeoDataFrame(
        dist_gdf.loc[lima_mask, ["ccdd", "nombdep", "geometry"]].copy(),
        geometry="geometry",
        crs="EPSG:4326",
    )
    if not lima_parts.empty:
        dissolved = lima_parts.dissolve(by="ccdd", as_index=False)
        dissolved["fuente"] = "INEI_CPV2025"
        combined = pd.concat(
            [
                pd.DataFrame(dpto_adj[["ccdd", "nombdep", "fuente", "geometry"]]),
                pd.DataFrame(dissolved[["ccdd", "nombdep", "fuente", "geometry"]]),
            ],
            ignore_index=True,
        )
        dpto_adj = gpd.GeoDataFrame(combined, geometry="geometry", crs="EPSG:4326")
    return dpto_adj, prov_out


def _filter_by_ccdd(gdf: gpd.GeoDataFrame, ccdd_filter: str) -> gpd.GeoDataFrame:
    mask = gdf["ccdd"].astype(str) == ccdd_filter
    return gpd.GeoDataFrame(gdf.loc[mask].copy(), geometry="geometry", crs=gdf.crs)


def _iter_rows(gdf: gpd.GeoDataFrame, cols: list[str]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    geom_list = list(gdf.geometry)
    col_lists = {col: gdf[col].astype(str).tolist() for col in cols}
    for idx, geom in enumerate(geom_list):
        rec: dict[str, Any] = {col: col_lists[col][idx] for col in cols}
        rec["geometry"] = geom
        records.append(rec)
    return records


def build_geographies(
    dataset_id: str,
    *,
    carto_dir: Path,
    output_dir: Path,
    control_distritos: pl.DataFrame | None = None,
    ccdd_filter: str | None = None,
    use_sedonadb: bool | None = None,
    require_complete_coverage: bool = False,
) -> GeoBuildResult:
    """Construye `unidades_geograficas.geoparquet` y `diccionario_geografico.parquet`."""
    dpto_raw = _read_gpkg(carto_dir / "DEPARTAMENTO.gpkg")
    prov_raw = _read_gpkg(carto_dir / "PROVINCIA.gpkg")
    dist_raw = _read_gpkg(carto_dir / "DISTRITO.gpkg")

    dpto_raw["ccdd"] = dpto_raw["ccdd"].astype(str).str.strip().str.zfill(2)
    prov_raw["ccdd"] = prov_raw["ccdd"].astype(str).str.strip().str.zfill(2)
    prov_raw["ccpp"] = prov_raw["ccpp"].astype(str).str.strip().str.zfill(2)
    dist_raw["ccdd"] = dist_raw["ccdd"].astype(str).str.strip().str.zfill(2)
    dist_raw["ccpp"] = dist_raw["ccpp"].astype(str).str.strip().str.zfill(2)
    dist_raw["ccdi"] = dist_raw["ccdi"].astype(str).str.strip().str.zfill(2)
    dist_raw["ubigeo"] = dist_raw["ubigeo"].astype(str).str.strip().str.zfill(6)

    if dataset_id == "censo_2025":
        dist_raw = _split_lima_2025_attrs(dist_raw)

    dpto_all, prov_all = _build_prov_and_dpto_frames(
        dpto_raw, prov_raw, dist_raw, dataset_id=dataset_id
    )

    pais_geom = dpto_raw.geometry.apply(_ensure_valid_4326).union_all()

    if ccdd_filter is not None:
        dpto_sel = _filter_by_ccdd(dpto_all, ccdd_filter)
        prov_sel = _filter_by_ccdd(prov_all, ccdd_filter)
        dist_sel = _filter_by_ccdd(dist_raw, ccdd_filter)
        ctrl_sel = (
            control_distritos.filter(pl.col("ubigeo_inei").str.starts_with(ccdd_filter))
            if control_distritos is not None
            else None
        )
    else:
        dpto_sel, prov_sel, dist_sel = dpto_all, prov_all, dist_raw
        ctrl_sel = control_distritos

    dist_sel, matched_districts, missing_polygons, excluded_polygons = _apply_control_filter(
        dist_sel, ctrl_sel
    )
    if require_complete_coverage and missing_polygons:
        raise ContractValidationError(
            f"Distritos de {dataset_id} sin polígono en cartografía: {missing_polygons[:10]}"
        )

    unit_rows: list[dict[str, Any]] = [
        {
            "geo_id": "pais:PER",
            "parent_geo_id": None,
            "geo_level": "pais",
            "codigo": "PER",
            "ubigeo": None,
            "cod_dpto": None,
            "cod_prov": None,
            "nombre": "Perú",
            "nombre_busqueda": "peru",
            "nombre_dpto": None,
            "nombre_prov": None,
            "nombre_dist": None,
            "area": "mixto",
            "geometry": pais_geom,
        }
    ]

    for rec in _iter_rows(dpto_sel, ["ccdd", "nombdep"]):
        ccdd = rec["ccdd"].zfill(2)
        nombre = rec["nombdep"].strip().title()
        unit_rows.append(
            {
                "geo_id": f"dpto:{ccdd}",
                "parent_geo_id": "pais:PER",
                "geo_level": "departamento",
                "codigo": ccdd,
                "ubigeo": None,
                "cod_dpto": ccdd,
                "cod_prov": None,
                "nombre": nombre,
                "nombre_busqueda": normalize_search_name(nombre),
                "nombre_dpto": nombre,
                "nombre_prov": None,
                "nombre_dist": None,
                "area": "mixto",
                "geometry": _ensure_valid_4326(rec["geometry"]),
            }
        )

    for rec in _iter_rows(prov_sel, ["ccdd", "ccpp", "nombprov", "nombdep"]):
        ccdd = rec["ccdd"].zfill(2)
        cod_prov = f"{ccdd}{rec['ccpp'].zfill(2)}"
        nombre_prov = rec["nombprov"].strip().title()
        nombre_dpto = rec["nombdep"].strip().title()
        unit_rows.append(
            {
                "geo_id": f"prov:{cod_prov}",
                "parent_geo_id": f"dpto:{ccdd}",
                "geo_level": "provincia",
                "codigo": cod_prov,
                "ubigeo": None,
                "cod_dpto": ccdd,
                "cod_prov": cod_prov,
                "nombre": nombre_prov,
                "nombre_busqueda": normalize_search_name(nombre_prov),
                "nombre_dpto": nombre_dpto,
                "nombre_prov": nombre_prov,
                "nombre_dist": None,
                "area": "mixto",
                "geometry": _ensure_valid_4326(rec["geometry"]),
            }
        )

    for rec in _iter_rows(dist_sel, ["ccdd", "ccpp", "ubigeo", "nombdist", "nombprov", "nombdep"]):
        ccdd = rec["ccdd"].zfill(2)
        cod_prov = f"{ccdd}{rec['ccpp'].zfill(2)}"
        ubigeo = rec["ubigeo"].zfill(6)
        nombre_dist = rec["nombdist"].strip().title()
        nombre_prov = rec["nombprov"].strip().title()
        nombre_dpto = rec["nombdep"].strip().title()
        unit_rows.append(
            {
                "geo_id": f"dist:{ubigeo}",
                "parent_geo_id": f"prov:{cod_prov}",
                "geo_level": "distrito",
                "codigo": ubigeo,
                "ubigeo": ubigeo,
                "cod_dpto": ccdd,
                "cod_prov": cod_prov,
                "nombre": nombre_dist,
                "nombre_busqueda": normalize_search_name(nombre_dist),
                "nombre_dpto": nombre_dpto,
                "nombre_prov": nombre_prov,
                "nombre_dist": nombre_dist,
                "area": "mixto",
                "geometry": _ensure_valid_4326(rec["geometry"]),
            }
        )

    base_gdf = gpd.GeoDataFrame(unit_rows, geometry="geometry", crs="EPSG:4326")
    engine_use_sedona = sedonadb_available() if use_sedonadb is None else use_sedonadb
    engine_name = "sedonadb" if engine_use_sedona else "shapely_pyproj"
    measured_pd = (
        measure_with_sedonadb(base_gdf)
        if engine_use_sedona
        else measure_with_shapely(base_gdf)
    )

    merged_pd = pd.merge(
        pd.DataFrame(base_gdf.drop(columns=["geometry"])),
        measured_pd,
        on="geo_id",
        how="inner",
        validate="one_to_one",
    )

    h3_r6: list[str] = []
    h3_r7: list[str] = []
    h3_r8: list[str] = []
    h3_r9: list[str] = []
    bboxes: list[list[float]] = []
    regiones: list[str] = []
    geoms: list[BaseGeometry] = []

    for row in merged_pd.to_dict("records"):
        geom = wkb.loads(bytes(row["geom_wkb"]))
        if not geom.is_valid or geom.is_empty:
            raise ContractValidationError(
                f"Geometría inválida/vacía tras reparación: {row['geo_id']}"
            )
        geoms.append(geom)
        lon = float(row["lon"])
        lat = float(row["lat"])
        h3_r6.append(h3.latlng_to_cell(lat, lon, 6))
        h3_r7.append(h3.latlng_to_cell(lat, lon, 7))
        h3_r8.append(h3.latlng_to_cell(lat, lon, 8))
        h3_r9.append(h3.latlng_to_cell(lat, lon, 9))
        bboxes.append(
            [float(row["xmin"]), float(row["ymin"]), float(row["xmax"]), float(row["ymax"])]
        )
        cod_dpto_val = row["cod_dpto"]
        cod_dpto_str = None if cod_dpto_val is None or pd.isna(cod_dpto_val) else str(cod_dpto_val)
        regiones.append(infer_region_natural(cod_dpto_str, str(row["geo_level"]), lon))

    merged_pd["region_natural"] = regiones
    merged_pd["bbox"] = bboxes
    merged_pd["h3_r6"] = h3_r6
    merged_pd["h3_r7"] = h3_r7
    merged_pd["h3_r8"] = h3_r8
    merged_pd["h3_r9"] = h3_r9

    dict_cols = [
        "geo_id",
        "parent_geo_id",
        "geo_level",
        "codigo",
        "ubigeo",
        "cod_dpto",
        "cod_prov",
        "nombre",
        "nombre_busqueda",
        "nombre_dpto",
        "nombre_prov",
        "nombre_dist",
        "area",
        "region_natural",
        "lon",
        "lat",
        "bbox",
        "area_km2",
        "h3_r6",
        "h3_r7",
        "h3_r8",
        "h3_r9",
    ]
    pl_data: dict[str, list[Any]] = {
        col: [
            None if isinstance(v, float) and math.isnan(v) else v
            for v in merged_pd[col].tolist()
        ]
        for col in dict_cols
    }
    dict_pl = pl.DataFrame(
        pl_data,
        schema={
            "geo_id": pl.String,
            "parent_geo_id": pl.String,
            "geo_level": pl.String,
            "codigo": pl.String,
            "ubigeo": pl.String,
            "cod_dpto": pl.String,
            "cod_prov": pl.String,
            "nombre": pl.String,
            "nombre_busqueda": pl.String,
            "nombre_dpto": pl.String,
            "nombre_prov": pl.String,
            "nombre_dist": pl.String,
            "area": pl.String,
            "region_natural": pl.String,
            "lon": pl.Float64,
            "lat": pl.Float64,
            "bbox": pl.List(pl.Float64),
            "area_km2": pl.Float64,
            "h3_r6": pl.String,
            "h3_r7": pl.String,
            "h3_r8": pl.String,
            "h3_r9": pl.String,
        },
    )
    dict_pl = validate_contract(
        dict_pl, DICCIONARIO_GEOGRAFICO_SCHEMA, label=f"diccionario_geografico ({dataset_id})"
    )

    output_dir.mkdir(parents=True, exist_ok=True)
    diccionario_path = output_dir / "diccionario_geografico.parquet"
    dict_pl.write_parquet(diccionario_path, compression="zstd", compression_level=6)

    geoparquet_path = output_dir / "unidades_geograficas.geoparquet"
    final_gdf = gpd.GeoDataFrame(
        merged_pd[dict_cols].copy(),
        geometry=geoms,
        crs="EPSG:4326",
    )
    final_gdf.to_parquet(geoparquet_path, compression="zstd")

    return GeoBuildResult(
        dataset_id=dataset_id,
        engine=engine_name,
        ccdd_filter=ccdd_filter,
        total_units=dict_pl.height,
        pais_units=int(dict_pl.filter(pl.col("geo_level") == "pais").height),
        departamento_units=int(dict_pl.filter(pl.col("geo_level") == "departamento").height),
        provincia_units=int(dict_pl.filter(pl.col("geo_level") == "provincia").height),
        distrito_units=int(dict_pl.filter(pl.col("geo_level") == "distrito").height),
        invalid_geometries=0,
        empty_geometries=0,
        matched_districts=matched_districts,
        missing_polygons=missing_polygons,
        excluded_polygons=excluded_polygons,
        geoparquet_path=geoparquet_path,
        diccionario_path=diccionario_path,
    )


__all__ = [
    "GeoBuildResult",
    "_ensure_valid_4326",
    "build_geographies",
    "normalize_search_name",
    "sedonadb_available",
]
