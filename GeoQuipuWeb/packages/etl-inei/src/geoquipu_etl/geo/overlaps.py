"""Cálculo de traslapes espaciales (`EPSG:6933`) y lectura normativa para armonización."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import geopandas as gpd
import pandas as pd
import polars as pl
from shapely import make_valid
from shapely.geometry import GeometryCollection, MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry

from geoquipu_etl.geo.build import sedonadb_available

OVERLAPS_SCHEMA: dict[str, pl.DataType] = {
    "source_geo_id": pl.String(),
    "target_geo_id": pl.String(),
    "area_interseccion": pl.Float64(),
    "peso_area_source": pl.Float64(),
}


def resolve_normas_csv(crosswalk_id: str, normas_csv: Path | None) -> Path | None:
    """Resuelve la ruta al CSV de normas legales para un `crosswalk_id`."""
    if normas_csv is not None:
        if not normas_csv.is_file():
            raise FileNotFoundError(f"No existe CSV de normas legales: {normas_csv}")
        return normas_csv

    candidates = [
        Path(__file__).resolve().parents[3] / "harmonization" / "normas" / f"{crosswalk_id}.csv",
        Path.cwd() / "packages" / "etl-inei" / "harmonization" / "normas" / f"{crosswalk_id}.csv",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def load_normative_splits(csv_path: Path | None) -> pl.DataFrame | None:
    """Carga el CSV normativo de escisiones y recodificaciones preservando UBIGEO como texto."""
    if csv_path is None:
        return None
    df = pl.read_csv(
        csv_path,
        schema_overrides={
            "ubigeo_nuevo": pl.String,
            "nombre_nuevo": pl.String,
            "ubigeo_madre": pl.String,
            "nombre_madre": pl.String,
            "norma_legal": pl.String,
            "fecha_publicacion": pl.String,
            "tipo_cambio": pl.String,
            "observaciones": pl.String,
        },
    )
    return df.with_columns(
        pl.col("ubigeo_nuevo").cast(pl.String).str.strip_chars().str.zfill(6),
        pl.col("ubigeo_madre").cast(pl.String).str.strip_chars().str.zfill(6),
    )


def extract_polygonal(geom: BaseGeometry) -> BaseGeometry:
    """Conserva únicamente polígonos válidos tras intersecciones o uniones."""
    fixed = geom if geom.is_valid else make_valid(geom)
    if isinstance(fixed, (Polygon, MultiPolygon)):
        return fixed
    if isinstance(fixed, GeometryCollection):
        polys: list[Polygon] = []
        for item in fixed.geoms:
            if isinstance(item, Polygon) and not item.is_empty:
                polys.append(item)
            elif isinstance(item, MultiPolygon) and not item.is_empty:
                polys.extend(list(item.geoms))
        if len(polys) == 1:
            return polys[0]
        if len(polys) > 1:
            return MultiPolygon(polys)
    return Polygon()


def _compute_overlaps_sedonadb(
    src_gdf: gpd.GeoDataFrame,
    tgt_gdf: gpd.GeoDataFrame,
) -> pl.DataFrame:
    import sedona.db  # type: ignore[import-not-found]

    sd: Any = sedona.db.connect()
    sd.create_data_frame(src_gdf[["geo_id", "geometry"]]).to_view("src_units", overwrite=True)
    sd.create_data_frame(tgt_gdf[["geo_id", "geometry"]]).to_view("tgt_units", overwrite=True)
    sql = """
    SELECT
      s.source_geo_id,
      t.target_geo_id,
      ST_Area(ST_Intersection(s.geom_s, t.geom_t)) / 1000000.0 AS area_interseccion,
      ST_Area(s.geom_s) / 1000000.0 AS area_source_km2
    FROM (
      SELECT
        geo_id AS source_geo_id,
        ST_Transform(ST_MakeValid(geometry), 'EPSG:4326', 'EPSG:6933') AS geom_s
      FROM src_units
    ) AS s
    JOIN (
      SELECT
        geo_id AS target_geo_id,
        ST_Transform(ST_MakeValid(geometry), 'EPSG:4326', 'EPSG:6933') AS geom_t
      FROM tgt_units
    ) AS t
      ON ST_Intersects(s.geom_s, t.geom_t)
    """
    pdf = cast(pd.DataFrame, sd.sql(sql).to_pandas())
    if pdf.empty:
        return pl.DataFrame(schema=OVERLAPS_SCHEMA)
    raw = pl.from_pandas(pdf)
    return (
        raw.filter((pl.col("area_interseccion") > 0.0) & (pl.col("area_source_km2") > 0.0))
        .with_columns(
            pl.col("source_geo_id").cast(pl.String),
            pl.col("target_geo_id").cast(pl.String),
            pl.col("area_interseccion").cast(pl.Float64),
            (pl.col("area_interseccion") / pl.col("area_source_km2"))
            .cast(pl.Float64)
            .alias("peso_area_source"),
        )
        .select(["source_geo_id", "target_geo_id", "area_interseccion", "peso_area_source"])
    )


def _compute_overlaps_shapely(
    src_gdf: gpd.GeoDataFrame,
    tgt_gdf: gpd.GeoDataFrame,
) -> pl.DataFrame:
    src_proj = src_gdf[["geo_id", "geometry"]].to_crs("EPSG:6933")
    tgt_proj = tgt_gdf[["geo_id", "geometry"]].to_crs("EPSG:6933")

    tgt_geoms = [extract_polygonal(geom) for geom in tgt_proj.geometry]
    tgt_ids = tgt_proj["geo_id"].astype(str).tolist()
    tgt_series = gpd.GeoSeries(tgt_geoms, crs="EPSG:6933")
    sindex = tgt_series.sindex

    rows: list[dict[str, Any]] = []
    src_ids = src_proj["geo_id"].astype(str).tolist()
    for s_id, s_geom_raw in zip(src_ids, src_proj.geometry, strict=True):
        s_geom = extract_polygonal(s_geom_raw)
        if s_geom.is_empty or s_geom.area <= 0.0:
            continue
        s_area_m2 = float(s_geom.area)
        for t_idx in sindex.query(s_geom, predicate="intersects"):
            t_geom = tgt_geoms[int(t_idx)]
            if t_geom.is_empty:
                continue
            inter = extract_polygonal(s_geom.intersection(t_geom))
            if inter.is_empty or inter.area <= 0.0:
                continue
            ov_m2 = float(inter.area)
            rows.append(
                {
                    "source_geo_id": s_id,
                    "target_geo_id": tgt_ids[int(t_idx)],
                    "area_interseccion": ov_m2 / 1_000_000.0,
                    "peso_area_source": ov_m2 / s_area_m2,
                }
            )
    if not rows:
        return pl.DataFrame(schema=OVERLAPS_SCHEMA)
    return pl.DataFrame(rows, schema=OVERLAPS_SCHEMA)


def compute_spatial_overlaps(
    src_gdf: gpd.GeoDataFrame,
    tgt_gdf: gpd.GeoDataFrame,
    *,
    use_sedonadb: bool | None = None,
) -> tuple[pl.DataFrame, str]:
    """Calcula traslapes espaciales entre polígonos de origen y destino en `EPSG:6933`."""
    if src_gdf.empty or tgt_gdf.empty:
        return pl.DataFrame(schema=OVERLAPS_SCHEMA), "empty"

    engine_use_sedona = sedonadb_available() if use_sedonadb is None else use_sedonadb
    if engine_use_sedona:
        return _compute_overlaps_sedonadb(src_gdf, tgt_gdf), "sedonadb"
    return _compute_overlaps_shapely(src_gdf, tgt_gdf), "shapely_pyproj"
