"""Construcción del crosswalk intercensal, geometrías armonizadas y PMTiles (`IMPL-02 §2.4`)."""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import geopandas as gpd
import polars as pl
from pydantic import BaseModel, Field
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from geoquipu_etl.geo.build import _ensure_valid_4326, normalize_search_name
from geoquipu_etl.geo.overlaps import (
    OVERLAPS_SCHEMA,
    compute_spatial_overlaps,
    extract_polygonal,
    load_normative_splits,
    resolve_normas_csv,
)
from geoquipu_etl.geo.tiles import build_pmtiles_from_geoparquet
from geoquipu_etl.publish.manifest import ArtifactEntry, sha256_file
from geoquipu_harmonization import (
    build_crosswalk_table,
    normalize_lima_ubigeo,
    validate_crosswalk_invariants,
)

_CHANGE_PRIORITY: dict[str, int] = {
    "fusion": 5,
    "escision": 4,
    "limite_ajustado": 3,
    "recodificacion": 2,
    "sin_cambio": 1,
}


class HarmonizationBuildResult(BaseModel):
    """Resultado verificable de la construcción de un crosswalk intercensal."""

    crosswalk_id: str
    from_dataset_id: str
    to_dataset_id: str
    engine: str
    source_districts: int
    target_districts: int
    crosswalk_rows: int
    clusters: int
    changes_count: int
    crosswalk_path: Path
    geoparquet_path: Path
    pmtiles_path: Path | None = None
    pmtiles_bytes: int = 0
    warnings: list[str] = Field(default_factory=list)


def _load_district_inputs(
    dataset_id: str,
    *,
    staging_root: Path,
) -> tuple[pl.DataFrame, gpd.GeoDataFrame]:
    ds_dir = staging_root / dataset_id
    geo_path = ds_dir / "geo" / "unidades_geograficas.geoparquet"
    if not geo_path.is_file():
        raise FileNotFoundError(f"No existe GeoParquet territorial para {dataset_id}: {geo_path}")

    gdf = gpd.read_parquet(geo_path)
    if gdf.crs is None:
        gdf = gdf.set_crs("EPSG:4326")
    elif gdf.crs.to_epsg() != 4326:
        gdf = gdf.to_crs("EPSG:4326")

    dist_gdf = gpd.GeoDataFrame(
        gdf.loc[gdf["geo_level"] == "distrito"].copy(),
        geometry="geometry",
        crs="EPSG:4326",
    )
    if dist_gdf.empty:
        raise ValueError(f"No existen geometrías de nivel distrito en {geo_path}")

    for str_col in ("geo_id", "codigo", "nombre"):
        if str_col in dist_gdf.columns:
            dist_gdf[str_col] = dist_gdf[str_col].astype(str)
    if "codigo" not in dist_gdf.columns:
        dist_gdf["codigo"] = dist_gdf["geo_id"].str.replace("dist:", "", regex=False)
    if "nombre" not in dist_gdf.columns:
        dist_gdf["nombre"] = dist_gdf["codigo"]
    if "area_km2" not in dist_gdf.columns:
        proj_areas = dist_gdf.to_crs("EPSG:6933").geometry.area / 1_000_000.0
        dist_gdf["area_km2"] = proj_areas.astype(float)

    geo_meta = pl.DataFrame(
        {
            "geo_id": dist_gdf["geo_id"].astype(str).tolist(),
            "codigo_geo": dist_gdf["codigo"].astype(str).str.zfill(6).tolist(),
            "nombre_geo": dist_gdf["nombre"].astype(str).tolist(),
            "area_km2": [float(v or 0.0) for v in dist_gdf["area_km2"].tolist()],
        }
    )

    ctrl_path = ds_dir / "control_distritos.parquet"
    if ctrl_path.is_file():
        ctrl = pl.read_parquet(ctrl_path)
        ubigeo_expr = pl.col("ubigeo_inei").cast(pl.String).str.strip_chars().str.zfill(6)
        units = (
            ctrl.select(
                ("dist:" + ubigeo_expr).alias("geo_id"),
                ubigeo_expr.alias("codigo"),
                pl.col("nombre").cast(pl.String).alias("nombre_ctrl"),
                pl.col("poblacion_censada").cast(pl.Float64).alias("poblacion_referencia"),
            )
            .join(geo_meta, on="geo_id", how="left")
            .with_columns(
                pl.coalesce([pl.col("nombre_geo"), pl.col("nombre_ctrl"), pl.col("codigo")]).alias(
                    "nombre"
                ),
                pl.col("area_km2").fill_null(0.0).cast(pl.Float64),
            )
            .select(["geo_id", "codigo", "nombre", "area_km2", "poblacion_referencia"])
        )
    else:
        agg_path = ds_dir / "agg" / "agregados_distrito.parquet"
        pop_df: pl.DataFrame | None = None
        if agg_path.is_file():
            agg = pl.read_parquet(agg_path)
            if "pob_censada" in agg.columns and "geo_id" in agg.columns:
                pop_df = agg.select(
                    pl.col("geo_id").cast(pl.String),
                    pl.col("pob_censada").cast(pl.Float64).alias("poblacion_referencia"),
                )
        units = geo_meta.rename({"codigo_geo": "codigo", "nombre_geo": "nombre"})
        if pop_df is not None:
            units = units.join(pop_df, on="geo_id", how="left").with_columns(
                pl.col("poblacion_referencia").fill_null(0.0)
            )
        elif "poblacion_referencia" in dist_gdf.columns:
            units = units.with_columns(
                pl.Series(
                    "poblacion_referencia",
                    [float(v or 0.0) for v in dist_gdf["poblacion_referencia"].tolist()],
                    dtype=pl.Float64,
                )
            )
        else:
            units = units.with_columns(pl.lit(0.0, dtype=pl.Float64).alias("poblacion_referencia"))

    return units, gpd.GeoDataFrame(
        dist_gdf[["geo_id", "codigo", "nombre", "geometry"]].copy(),
        geometry="geometry",
        crs="EPSG:4326",
    )


def _dissolve_harmonized_geometries(
    *,
    crosswalk_df: pl.DataFrame,
    from_units: pl.DataFrame,
    to_units: pl.DataFrame,
    src_gdf: gpd.GeoDataFrame,
    tgt_gdf: gpd.GeoDataFrame,
) -> gpd.GeoDataFrame:
    name_by_code: dict[str, str] = {}
    for row in from_units.select(["codigo", "nombre"]).to_dicts():
        code = normalize_lima_ubigeo(str(row["codigo"]).zfill(6))
        name_by_code.setdefault(code, str(row["nombre"]))
    for row in to_units.select(["codigo", "nombre"]).to_dicts():
        code = normalize_lima_ubigeo(str(row["codigo"]).zfill(6))
        name_by_code.setdefault(code, str(row["nombre"]))

    src_to_harm: dict[str, str] = {}
    tgt_to_harm: dict[str, str] = {}
    cluster_rows: dict[str, list[dict[str, Any]]] = {}
    for row in crosswalk_df.to_dicts():
        h_gid = str(row["harmonized_geo_id"])
        src_to_harm[str(row["source_geo_id"])] = h_gid
        tgt_to_harm[str(row["target_geo_id"])] = h_gid
        cluster_rows.setdefault(h_gid, []).append(row)

    geoms_by_harm: dict[str, list[BaseGeometry]] = {}
    for gid, geom in zip(src_gdf["geo_id"].astype(str).tolist(), src_gdf.geometry, strict=True):
        h_gid = src_to_harm.get(gid)
        if h_gid is not None:
            geoms_by_harm.setdefault(h_gid, []).append(_ensure_valid_4326(geom))
    for gid, geom in zip(tgt_gdf["geo_id"].astype(str).tolist(), tgt_gdf.geometry, strict=True):
        h_gid = tgt_to_harm.get(gid)
        if h_gid is not None:
            geoms_by_harm.setdefault(h_gid, []).append(_ensure_valid_4326(geom))

    records: list[dict[str, Any]] = []
    for h_gid in sorted(cluster_rows):
        poly_list = geoms_by_harm.get(h_gid, [])
        if not poly_list:
            raise ValueError(f"Clúster armonizado sin polígonos fuente ni destino: {h_gid}")
        unioned = extract_polygonal(unary_union(poly_list))
        valid_geom = _ensure_valid_4326(unioned)

        rows_h = cluster_rows[h_gid]
        canon_code = h_gid.rsplit(":", 1)[-1].zfill(6)
        cod_dpto = canon_code[:2]
        cod_prov = canon_code[:4]
        tipos = [str(r["tipo_cambio"]) for r in rows_h]
        tipo_cluster = max(tipos, key=lambda t: _CHANGE_PRIORITY.get(t, 0))
        normas = sorted({str(r["norma_legal"]) for r in rows_h if r.get("norma_legal")})
        s_ids = sorted({str(r["source_geo_id"]) for r in rows_h})
        t_ids = sorted({str(r["target_geo_id"]) for r in rows_h})
        nombre = name_by_code.get(canon_code, canon_code)
        if len(s_ids) > 1:
            part_names = [
                name_by_code.get(sid.replace("dist:", ""), sid.replace("dist:", ""))
                for sid in s_ids
            ]
            nombre = " / ".join(dict.fromkeys(part_names))

        records.append(
            {
                "geo_id": h_gid,
                "parent_geo_id": f"prov:{cod_prov}",
                "geo_level": "distrito",
                "codigo": canon_code,
                "ubigeo": canon_code,
                "cod_dpto": cod_dpto,
                "cod_prov": cod_prov,
                "nombre": nombre,
                "nombre_busqueda": normalize_search_name(nombre),
                "crosswalk_id": str(rows_h[0]["crosswalk_id"]),
                "harmonized_geo_id": h_gid,
                "tipo_cambio": tipo_cluster,
                "norma_legal": "; ".join(normas) if normas else None,
                "n_source_units": len(s_ids),
                "n_target_units": len(t_ids),
                "source_geo_ids": ",".join(s_ids),
                "target_geo_ids": ",".join(t_ids),
                "geometry": valid_geom,
            }
        )

    out_gdf = gpd.GeoDataFrame(records, geometry="geometry", crs="EPSG:4326")
    proj_area = out_gdf.to_crs("EPSG:6933").geometry.area / 1_000_000.0
    out_gdf["area_km2"] = proj_area.astype(float)
    return out_gdf


def _merge_release_crosswalk(new_df: pl.DataFrame, release_cw_path: Path) -> pl.DataFrame:
    if not release_cw_path.is_file():
        return new_df
    existing = pl.read_parquet(release_cw_path)
    cw_ids = set(new_df["crosswalk_id"].unique().to_list())
    kept = existing.filter(~pl.col("crosswalk_id").is_in(list(cw_ids)))
    if kept.height == 0:
        return new_df
    return pl.concat([kept, new_df], how="vertical")


def _update_release_manifest(
    release_dir: Path,
    copied_paths: list[Path],
) -> None:
    manifest_path = release_dir / "manifest.json"
    if not manifest_path.is_file():
        return
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    harm_section = dict(raw.get("harmonization") or {})
    for file_path in copied_paths:
        rel = file_path.relative_to(release_dir).as_posix()
        rows: int | None = None
        if file_path.suffix.lower() in {".parquet", ".geoparquet"}:
            rows = int(pl.scan_parquet(file_path).select(pl.len()).collect().item())
        harm_section[rel] = ArtifactEntry(
            relative_path=rel,
            sha256=sha256_file(file_path),
            bytes=file_path.stat().st_size,
            rows=rows,
        ).model_dump()
    raw["harmonization"] = harm_section
    raw["updated_at_utc"] = datetime.now(UTC).isoformat()
    manifest_path.write_text(json.dumps(raw, indent=2, ensure_ascii=False), encoding="utf-8")


def build_harmonization_artifacts(
    from_dataset_id: str,
    to_dataset_id: str,
    *,
    crosswalk_id: str = "2017_2025",
    staging_root: Path,
    release_dir: Path | None = None,
    normas_csv: Path | None = None,
    overlap_threshold: float = 0.01,
    use_sedonadb: bool | None = None,
    build_tiles: bool = True,
) -> HarmonizationBuildResult:
    """Construye `ubigeo_crosswalk`, GeoParquet armonizado y `harm_<id>.pmtiles`."""
    from_units, src_gdf = _load_district_inputs(from_dataset_id, staging_root=staging_root)
    to_units, tgt_gdf = _load_district_inputs(to_dataset_id, staging_root=staging_root)

    overlaps_df, engine_name = compute_spatial_overlaps(
        src_gdf, tgt_gdf, use_sedonadb=use_sedonadb
    )
    resolved_normas = resolve_normas_csv(crosswalk_id, normas_csv)
    normative_df = load_normative_splits(resolved_normas)

    crosswalk_df = build_crosswalk_table(
        crosswalk_id=crosswalk_id,
        from_dataset_id=from_dataset_id,
        to_dataset_id=to_dataset_id,
        source_units=from_units.select(["geo_id", "codigo", "area_km2", "poblacion_referencia"]),
        target_units=to_units.select(["geo_id", "codigo", "area_km2", "poblacion_referencia"]),
        spatial_overlaps=overlaps_df,
        normative_splits=normative_df,
        overlap_threshold=overlap_threshold,
    )
    validate_crosswalk_invariants(crosswalk_df)

    harm_dir = staging_root / "harmonization" / crosswalk_id
    harm_dir.mkdir(parents=True, exist_ok=True)
    crosswalk_path = harm_dir / "ubigeo_crosswalk.parquet"
    crosswalk_df.write_parquet(crosswalk_path, compression="zstd", compression_level=6)

    harm_gdf = _dissolve_harmonized_geometries(
        crosswalk_df=crosswalk_df,
        from_units=from_units,
        to_units=to_units,
        src_gdf=src_gdf,
        tgt_gdf=tgt_gdf,
    )
    geoparquet_path = harm_dir / f"unidades_armonizadas_{crosswalk_id}.geoparquet"
    harm_gdf.to_parquet(geoparquet_path, compression="zstd")

    pmtiles_path: Path | None = None
    pmtiles_bytes = 0
    if build_tiles:
        target_pmtiles = harm_dir / f"harm_{crosswalk_id}.pmtiles"
        tiles_res = build_pmtiles_from_geoparquet(
            f"harm_{crosswalk_id}",
            geoparquet_path=geoparquet_path,
            fgb_dir=harm_dir / "fgb",
            pmtiles_path=target_pmtiles,
        )
        pmtiles_path = tiles_res.pmtiles_path
        pmtiles_bytes = tiles_res.pmtiles_bytes

    warnings: list[str] = []
    if from_units.height > len(src_gdf):
        warnings.append(
            f"{from_dataset_id}: {from_units.height - len(src_gdf)} distritos sin polígono base."
        )
    if to_units.height > len(tgt_gdf):
        warnings.append(
            f"{to_dataset_id}: {to_units.height - len(tgt_gdf)} distritos sin polígono base; "
            "asignados por norma legal."
        )

    if release_dir is not None:
        rel_harm_dir = release_dir / "harmonization"
        rel_harm_dir.mkdir(parents=True, exist_ok=True)
        rel_cw_path = rel_harm_dir / "ubigeo_crosswalk.parquet"
        merged_cw = _merge_release_crosswalk(crosswalk_df, rel_cw_path)
        validate_crosswalk_invariants(merged_cw)
        merged_cw.write_parquet(rel_cw_path, compression="zstd", compression_level=6)

        rel_geoparquet = rel_harm_dir / f"unidades_armonizadas_{crosswalk_id}.geoparquet"
        shutil.copy2(geoparquet_path, rel_geoparquet)
        copied = [rel_cw_path, rel_geoparquet]

        if pmtiles_path is not None and pmtiles_path.is_file():
            rel_tile = release_dir / "tiles" / f"harm_{crosswalk_id}.pmtiles"
            rel_tile.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(pmtiles_path, rel_tile)
            copied.append(rel_tile)

        _update_release_manifest(release_dir, copied)

    clusters = int(crosswalk_df["harmonized_geo_id"].n_unique())
    changes_count = int(crosswalk_df.filter(pl.col("tipo_cambio") != "sin_cambio").height)
    return HarmonizationBuildResult(
        crosswalk_id=crosswalk_id,
        from_dataset_id=from_dataset_id,
        to_dataset_id=to_dataset_id,
        engine=engine_name,
        source_districts=from_units.height,
        target_districts=to_units.height,
        crosswalk_rows=crosswalk_df.height,
        clusters=clusters,
        changes_count=changes_count,
        crosswalk_path=crosswalk_path,
        geoparquet_path=geoparquet_path,
        pmtiles_path=pmtiles_path,
        pmtiles_bytes=pmtiles_bytes,
        warnings=warnings,
    )


__all__ = [
    "OVERLAPS_SCHEMA",
    "HarmonizationBuildResult",
    "build_harmonization_artifacts",
    "compute_spatial_overlaps",
]
