"""Medición geométrica (`SedonaDB`/`Shapely`), validación EPSG:4326 y topónimos."""

from __future__ import annotations

import importlib.util
import re
import unicodedata
from typing import Any, cast

import geopandas as gpd
import pandas as pd
from shapely import make_valid, wkb
from shapely.geometry.base import BaseGeometry

from geoquipu_etl.contracts import ContractValidationError

_WHITESPACE_RE = re.compile(r"\s+")

_DEPT_NATURAL_REGION: dict[str, str] = {
    "01": "selva",
    "02": "sierra",
    "03": "sierra",
    "04": "sierra",
    "05": "sierra",
    "06": "sierra",
    "07": "lima_metropolitana",
    "08": "sierra",
    "09": "sierra",
    "10": "selva",
    "11": "costa",
    "12": "sierra",
    "13": "costa",
    "14": "costa",
    "15": "lima_metropolitana",
    "16": "selva",
    "17": "selva",
    "18": "sierra",
    "19": "sierra",
    "20": "costa",
    "21": "sierra",
    "22": "selva",
    "23": "costa",
    "24": "costa",
    "25": "selva",
    "26": "sierra",
    "27": "lima_metropolitana",
}


def sedonadb_available() -> bool:
    """Indica si `Apache SedonaDB` (`sedona.db`) está instalado en el entorno."""
    try:
        return importlib.util.find_spec("sedona.db") is not None
    except ModuleNotFoundError:
        return False


def normalize_search_name(name: str) -> str:
    """Normaliza un topónimo a minúsculas sin tildes para búsqueda tolerante."""
    decomposed = unicodedata.normalize("NFKD", name.strip())
    ascii_text = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return _WHITESPACE_RE.sub(" ", ascii_text.lower()).strip()


def infer_region_natural(cod_dpto: str | None, geo_level: str, lon: float) -> str:
    """Infiere región natural aproximada por código departamental y longitud."""
    if geo_level == "pais":
        return "sierra"
    if cod_dpto in _DEPT_NATURAL_REGION:
        if cod_dpto == "18" and lon < -71.15:
            return "costa"
        return _DEPT_NATURAL_REGION[cod_dpto]
    return "sierra"


def ensure_valid_4326(geom: BaseGeometry | None) -> BaseGeometry:
    """Valida y repara geometrías vacías o inválidas en EPSG:4326."""
    if geom is None or geom.is_empty:
        raise ContractValidationError("Se detectó una geometría vacía en las capas cartográficas.")
    fixed = geom if geom.is_valid else make_valid(geom)
    if not fixed.is_valid or fixed.is_empty:
        raise ContractValidationError("No se pudo reparar una geometría inválida en EPSG:4326.")
    return fixed


_ensure_valid_4326 = ensure_valid_4326


def measure_with_sedonadb(gdf: gpd.GeoDataFrame) -> pd.DataFrame:
    """Calcula WKB válido, área (km² EPSG:6933), punto interior y bbox con SedonaDB."""
    import sedona.db  # type: ignore[import-not-found]

    sd: Any = sedona.db.connect()
    sdf = sd.create_data_frame(gdf[["geo_id", "geometry"]])
    sdf.to_view("geo_units", overwrite=True)
    sql = """
    SELECT
      geo_id,
      ST_AsBinary(ST_MakeValid(geometry)) AS geom_wkb,
      ST_Area(
        ST_Transform(ST_MakeValid(geometry), 'EPSG:4326', 'EPSG:6933')
      ) / 1000000.0 AS area_km2,
      ST_X(ST_PointOnSurface(ST_MakeValid(geometry))) AS lon,
      ST_Y(ST_PointOnSurface(ST_MakeValid(geometry))) AS lat,
      ST_XMin(geometry) AS xmin,
      ST_YMin(geometry) AS ymin,
      ST_XMax(geometry) AS xmax,
      ST_YMax(geometry) AS ymax
    FROM geo_units
    """
    return cast(pd.DataFrame, sd.sql(sql).to_pandas())


def measure_with_shapely(gdf: gpd.GeoDataFrame) -> pd.DataFrame:
    """Calcula WKB válido, área (km² EPSG:6933), punto interior y bbox con Shapely/pyproj."""
    geo_ids = gdf["geo_id"].astype(str).tolist()
    valid_geoms = [ensure_valid_4326(geom) for geom in gdf.geometry]
    projected_areas = gpd.GeoSeries(valid_geoms, crs="EPSG:4326").to_crs("EPSG:6933").area
    records: list[dict[str, Any]] = []
    for geo_id, valid_geom, proj_area in zip(
        geo_ids, valid_geoms, projected_areas.tolist(), strict=True
    ):
        rep = valid_geom.representative_point()
        minx, miny, maxx, maxy = valid_geom.bounds
        records.append(
            {
                "geo_id": geo_id,
                "geom_wkb": wkb.dumps(valid_geom),
                "area_km2": float(proj_area) / 1_000_000.0,
                "lon": float(rep.x),
                "lat": float(rep.y),
                "xmin": float(minx),
                "ymin": float(miny),
                "xmax": float(maxx),
                "ymax": float(maxy),
            }
        )
    return pd.DataFrame.from_records(records)
