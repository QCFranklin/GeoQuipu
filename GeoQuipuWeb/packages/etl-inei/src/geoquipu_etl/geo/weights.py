"""Construcción de matrices de pesos espaciales `W` (Queen + política `knn1`) (`IMPL-01 §2.5`)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

import geopandas as gpd
import numpy as np
from pydantic import BaseModel, Field
from shapely import STRtree, make_valid
from shapely.geometry.base import BaseGeometry

from geoquipu_etl.contracts import ContractValidationError

DEFAULT_WEIGHT_LEVELS: tuple[str, ...] = ("departamento", "provincia", "distrito")


class LevelWeightsReport(BaseModel):
    """Reporte auditable de vecindad e islas para un nivel geográfico."""

    geo_level: str
    unit_count: int
    islands_before_policy: list[str] = Field(default_factory=list)
    knn1_links_added: dict[str, str] = Field(default_factory=dict)
    islands_after_policy: list[str] = Field(default_factory=list)
    gal_path: Path


class WeightsBuildResult(BaseModel):
    """Resultado completo de `build-weights` para un `dataset_id`."""

    dataset_id: str
    island_policy: Literal["knn1", "none"]
    levels: list[LevelWeightsReport] = Field(default_factory=list)
    report_path: Path


def _valid_geom(geom: BaseGeometry) -> BaseGeometry:
    fixed = geom if geom.is_valid else make_valid(geom)
    if not fixed.is_valid or fixed.is_empty:
        raise ContractValidationError("Geometría inválida/vacía al calcular matriz de pesos W.")
    return fixed


def _build_queen_neighbors(geoms: list[BaseGeometry], ids: list[str]) -> dict[str, set[str]]:
    neighbors: dict[str, set[str]] = {gid: set() for gid in ids}
    if len(ids) <= 1:
        return neighbors

    tree = STRtree(geoms)
    left, right = tree.query(geoms, predicate="intersects")
    for idx_i, idx_j in zip(left.tolist(), right.tolist(), strict=True):
        if idx_i != idx_j:
            neighbors[ids[idx_i]].add(ids[idx_j])
            neighbors[ids[idx_j]].add(ids[idx_i])
    return neighbors


def _connect_islands_knn1(
    sub_gdf: gpd.GeoDataFrame,
    ids: list[str],
    neighbors: dict[str, set[str]],
) -> tuple[list[str], dict[str, str], list[str]]:
    islands_before = sorted(gid for gid in ids if not neighbors[gid])
    knn1_links: dict[str, str] = {}
    if not islands_before or len(ids) <= 1:
        islands_after = sorted(gid for gid in ids if not neighbors[gid])
        return islands_before, knn1_links, islands_after

    centroids_6933 = sub_gdf.to_crs("EPSG:6933").geometry.centroid
    coords = np.column_stack([centroids_6933.x.to_numpy(), centroids_6933.y.to_numpy()])
    id_to_idx = {gid: idx for idx, gid in enumerate(ids)}

    for island_id in islands_before:
        i = id_to_idx[island_id]
        dists = np.hypot(coords[:, 0] - coords[i, 0], coords[:, 1] - coords[i, 1])
        dists[i] = np.inf
        nearest_idx = int(np.argmin(dists))
        nearest_id = ids[nearest_idx]
        neighbors[island_id].add(nearest_id)
        neighbors[nearest_id].add(island_id)
        knn1_links[island_id] = nearest_id

    islands_after = sorted(gid for gid in ids if not neighbors[gid])
    return islands_before, knn1_links, islands_after


def _write_gal_file(
    gal_path: Path,
    *,
    dataset_id: str,
    ids: list[str],
    neighbors: dict[str, set[str]],
) -> Path:
    gal_path.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = [f"0 {len(ids)} {dataset_id} geo_id"]
    for gid in ids:
        nbrs = sorted(neighbors[gid])
        lines.append(f"{gid} {len(nbrs)}")
        lines.append(" ".join(nbrs) if nbrs else "")
    gal_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return gal_path


def build_weights(
    dataset_id: str,
    *,
    geoparquet_path: Path,
    output_dir: Path,
    levels: tuple[str, ...] = DEFAULT_WEIGHT_LEVELS,
    island_policy: Literal["knn1", "none"] = "knn1",
) -> WeightsBuildResult:
    """Genera matrices `.gal` Queen por nivel con reparación simétrica de islas (`knn1`)."""
    if not geoparquet_path.is_file():
        raise FileNotFoundError(
            f"No existe GeoParquet para calcular pesos W ({dataset_id}): {geoparquet_path}"
        )

    gdf = gpd.read_parquet(geoparquet_path)
    if gdf.crs is None:
        gdf = gdf.set_crs("EPSG:4326")
    elif gdf.crs.to_epsg() != 4326:
        gdf = gdf.to_crs("EPSG:4326")

    output_dir.mkdir(parents=True, exist_ok=True)
    reports: list[LevelWeightsReport] = []

    for lvl in levels:
        sub = gdf.loc[gdf["geo_level"] == lvl].sort_values("geo_id").reset_index(drop=True)
        if sub.empty:
            continue
        sub_gdf = gpd.GeoDataFrame(sub, geometry="geometry", crs="EPSG:4326")
        ids = sub_gdf["geo_id"].astype(str).tolist()
        valid_geoms = [_valid_geom(g) for g in sub_gdf.geometry]

        neighbors = _build_queen_neighbors(valid_geoms, ids)
        islands_before = sorted(gid for gid in ids if not neighbors[gid])
        knn1_links: dict[str, str] = {}
        islands_after = islands_before

        if island_policy == "knn1":
            islands_before, knn1_links, islands_after = _connect_islands_knn1(
                sub_gdf, ids, neighbors
            )

        suffix = "queen_knn1" if island_policy == "knn1" else "queen"
        gal_path = _write_gal_file(
            output_dir / f"{lvl}_{suffix}.gal",
            dataset_id=dataset_id,
            ids=ids,
            neighbors=neighbors,
        )
        reports.append(
            LevelWeightsReport(
                geo_level=lvl,
                unit_count=len(ids),
                islands_before_policy=islands_before,
                knn1_links_added=knn1_links,
                islands_after_policy=islands_after,
                gal_path=gal_path,
            )
        )

    report_path = output_dir / "islands_report.json"
    result = WeightsBuildResult(
        dataset_id=dataset_id,
        island_policy=island_policy,
        levels=reports,
        report_path=report_path,
    )
    report_path.write_text(
        json.dumps(result.model_dump(mode="json"), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return result
