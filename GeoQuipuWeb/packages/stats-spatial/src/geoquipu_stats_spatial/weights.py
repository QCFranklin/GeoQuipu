"""Pesos espaciales en memoria, alineación y política de islas [SPEC-04 §2, IMPL-03 §2.3]."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

import geopandas as gpd
import numpy as np
from libpysal.weights import KNN, DistanceBand, Queen, Rook, W, w_subset
from pydantic import BaseModel, ConfigDict, Field
from scipy.spatial import KDTree

from geoquipu_core import AnalysisPreconditionFailedError, SpatialWeightsProvenance

WeightsType = Literal["queen", "rook", "knn", "distance_band", "gal"]
IslandsPolicy = Literal["knn1", "drop"]

# CRS métrico oficial para Perú (UTM Zona 18S) al calcular distancias KNN / DistanceBand
_PERU_METRIC_CRS = "EPSG:32718"


class WeightsSpec(BaseModel):
    """Especificación declarativa de matriz de pesos espaciales."""

    model_config = ConfigDict(extra="forbid")

    type: WeightsType = "queen"
    islands_policy: IslandsPolicy = "knn1"
    k: int = Field(default=6, ge=1, le=100)
    distance_km: float | None = Field(default=None, gt=0.0)
    transformation: Literal["r", "b", "v", "o"] = "r"


@dataclass(slots=True)
class PreparedWeights:
    """Matriz W validada, alineada y sin islas sin resolver."""

    w: W
    kept_ids: list[str]
    dropped_ids: list[str]
    island_ids: list[str]
    knn1_links: dict[str, str]
    n_islands_initial: int
    n_islands_final: int
    weights_type: str
    islands_policy: IslandsPolicy
    provenance: SpatialWeightsProvenance


def parse_gal_text(gal_text: str) -> W:
    """Parsea un texto en formato GeoDa `.gal` completamente en memoria (sin lectura de disco)."""
    lines = gal_text.splitlines()
    if not lines:
        raise AnalysisPreconditionFailedError("El contenido `.gal` está vacío.")

    header_tokens = lines[0].strip().split()
    if not header_tokens:
        raise AnalysisPreconditionFailedError("Encabezado `.gal` inválido o vacío.")

    try:
        if len(header_tokens) >= 2 and header_tokens[0] == "0":
            n_obs = int(header_tokens[1])
        else:
            n_obs = int(header_tokens[0])
    except ValueError as exc:
        raise AnalysisPreconditionFailedError(
            f"No se pudo interpretar el número de unidades en el encabezado `.gal`: '{lines[0]}'."
        ) from exc

    if n_obs <= 0:
        raise AnalysisPreconditionFailedError("El archivo `.gal` no contiene unidades espaciales.")

    neighbors: dict[str, list[str]] = {}
    id_order: list[str] = []
    idx = 1
    total_lines = len(lines)

    while len(id_order) < n_obs and idx < total_lines:
        header = lines[idx].strip()
        idx += 1
        if not header:
            continue
        parts = header.split()
        if len(parts) < 2:
            raise AnalysisPreconditionFailedError(
                f"Registro `.gal` mal formado en línea {idx}: '{header}'."
            )
        obs_id = str(parts[0])
        try:
            k = int(parts[1])
        except ValueError as exc:
            raise AnalysisPreconditionFailedError(
                f"Conteo de vecinos inválido en línea {idx}: '{header}'."
            ) from exc

        id_order.append(obs_id)
        if k == 0:
            neighbors[obs_id] = []
            if idx < total_lines and not lines[idx].strip():
                idx += 1
            continue

        collected: list[str] = []
        while len(collected) < k and idx < total_lines:
            nbr_tokens = lines[idx].strip().split()
            idx += 1
            collected.extend(str(tok) for tok in nbr_tokens)

        if len(collected) != k:
            raise AnalysisPreconditionFailedError(
                f"Se esperaban {k} vecinos para '{obs_id}' en `.gal`, "
                f"pero se encontraron {len(collected)}."
            )
        neighbors[obs_id] = collected

    if len(id_order) != n_obs:
        raise AnalysisPreconditionFailedError(
            f"El contenido `.gal` declaró {n_obs} unidades pero solo contiene {len(id_order)}."
        )

    return W(neighbors, id_order=id_order, silence_warnings=True)


def _to_metric_points(
    *,
    gdf: gpd.GeoDataFrame | None,
    geo_id_col: str,
    lon_lat_by_id: dict[str, tuple[float, float]] | None,
    ordered_ids: Sequence[str],
) -> np.ndarray | None:
    """Extrae coordenadas planas métricas por ID manteniendo el orden exacto de `ordered_ids`."""
    if gdf is not None and geo_id_col in gdf.columns:
        working = gdf[[geo_id_col, gdf.geometry.name]].copy()
        working[geo_id_col] = working[geo_id_col].astype(str)
        if working.crs is not None:
            if working.crs.is_geographic:
                working = working.to_crs(_PERU_METRIC_CRS)
        else:
            # Si las coordenadas lucen como lon/lat geográficas del Perú, proyectar a UTM 18S
            bounds = working.total_bounds
            if len(bounds) == 4 and abs(bounds[0]) <= 180.0 and abs(bounds[1]) <= 90.0:
                working = working.set_crs("EPSG:4326").to_crs(_PERU_METRIC_CRS)
        centroids = working.geometry.centroid
        by_id: dict[str, tuple[float, float]] = {
            str(gid): (float(geom.x), float(geom.y))
            for gid, geom in zip(working[geo_id_col], centroids, strict=True)
            if geom is not None and not geom.is_empty
        }
        if all(gid in by_id for gid in ordered_ids):
            return np.array([by_id[gid] for gid in ordered_ids], dtype=float)

    if lon_lat_by_id and all(gid in lon_lat_by_id for gid in ordered_ids):
        lons = [lon_lat_by_id[gid][0] for gid in ordered_ids]
        lats = [lon_lat_by_id[gid][1] for gid in ordered_ids]
        series = gpd.GeoSeries.from_xy(lons, lats, crs="EPSG:4326").to_crs(_PERU_METRIC_CRS)
        return np.column_stack([series.x.to_numpy(dtype=float), series.y.to_numpy(dtype=float)])

    return None


def build_weights_from_geodataframe(
    gdf: gpd.GeoDataFrame,
    spec: WeightsSpec | None = None,
    *,
    geo_id_col: str = "geo_id",
) -> W:
    """Construye una matriz de pesos `libpysal.weights.W` en memoria desde un GeoDataFrame."""
    cfg = spec or WeightsSpec()
    if geo_id_col not in gdf.columns:
        raise AnalysisPreconditionFailedError(
            f"La columna identificadora '{geo_id_col}' no existe en el GeoDataFrame."
        )
    if gdf.empty:
        raise AnalysisPreconditionFailedError("El GeoDataFrame espacial está vacío.")

    ids = [str(v) for v in gdf[geo_id_col].tolist()]
    if len(set(ids)) != len(ids):
        raise AnalysisPreconditionFailedError(
            f"Existen identificadores '{geo_id_col}' duplicados en el GeoDataFrame."
        )

    geom_col = gdf.geometry.name
    working = gpd.GeoDataFrame(
        {
            geo_id_col: gdf[geo_id_col].astype(str).tolist(),
            geom_col: gdf.geometry.tolist(),
        },
        geometry=geom_col,
        crs=gdf.crs,
    )

    if cfg.type == "queen":
        w_queen = Queen.from_dataframe(
            working,
            ids=ids,
            use_index=False,
            silence_warnings=True,
        )
        if not isinstance(w_queen, W):
            raise AnalysisPreconditionFailedError("La construcción Queen no retornó una matriz W.")
        return w_queen
    if cfg.type == "rook":
        w_rook = Rook.from_dataframe(
            working,
            ids=ids,
            use_index=False,
            silence_warnings=True,
        )
        if not isinstance(w_rook, W):
            raise AnalysisPreconditionFailedError("La construcción Rook no retornó una matriz W.")
        return w_rook

    coords = _to_metric_points(
        gdf=working,
        geo_id_col=geo_id_col,
        lon_lat_by_id=None,
        ordered_ids=ids,
    )
    if coords is None:
        raise AnalysisPreconditionFailedError(
            "No fue posible extraer centroides válidos para construir pesos basados en distancia."
        )

    if cfg.type == "knn":
        k_eff = min(cfg.k, max(1, len(ids) - 1))
        return KNN(coords, k=k_eff, ids=ids, silence_warnings=True)

    if cfg.type == "distance_band":
        if cfg.distance_km is None:
            raise AnalysisPreconditionFailedError(
                "El tipo de pesos 'distance_band' requiere especificar 'distance_km'."
            )
        threshold_m = cfg.distance_km * 1000.0
        return DistanceBand(
            coords,
            threshold=threshold_m,
            ids=ids,
            binary=True,
            silence_warnings=True,
        )

    raise AnalysisPreconditionFailedError(
        f"No se puede construir matriz de tipo '{cfg.type}' directamente desde GeoDataFrame."
    )


def _clone_and_align_w(w: W, target_ids: Sequence[str]) -> W:
    """Subconjunta o reordena `w` exactamente al orden de `target_ids` sin mutar el original."""
    target_set = set(target_ids)
    missing = [gid for gid in target_ids if gid not in w.id2i]
    if missing:
        sample = ", ".join(missing[:5])
        raise AnalysisPreconditionFailedError(
            f"{len(missing)} unidad(es) no existen en la matriz de pesos espaciales ({sample})."
        )

    if len(target_ids) != w.n or set(w.id_order) != target_set:
        subset = w_subset(w, list(target_ids), silence_warnings=True)
        # Reordenar explícitamente al orden exacto de target_ids
        ordered_neighbors = {gid: list(subset.neighbors.get(gid, [])) for gid in target_ids}
        ordered_weights = {gid: list(subset.weights.get(gid, [])) for gid in target_ids}
        return W(
            ordered_neighbors,
            weights=ordered_weights,
            id_order=list(target_ids),
            silence_warnings=True,
        )

    ordered_neighbors = {gid: list(w.neighbors.get(gid, [])) for gid in target_ids}
    ordered_weights = {gid: list(w.weights.get(gid, [])) for gid in target_ids}
    return W(
        ordered_neighbors,
        weights=ordered_weights,
        id_order=list(target_ids),
        silence_warnings=True,
    )


def _connect_islands_knn1(
    w: W,
    ordered_ids: Sequence[str],
    coords: np.ndarray,
) -> tuple[W, dict[str, str]]:
    """Conecta simétricamente cada isla con su vecino más cercano (k=1)."""
    if len(ordered_ids) < 2:
        raise AnalysisPreconditionFailedError(
            "Se requieren al menos 2 unidades para conectar islas mediante knn1."
        )

    id_to_pos = {gid: idx for idx, gid in enumerate(ordered_ids)}
    tree = KDTree(coords)
    neighbors: dict[str, list[Any]] = {gid: list(w.neighbors.get(gid, [])) for gid in ordered_ids}
    links: dict[str, str] = {}

    for island_id in w.islands:
        pos = id_to_pos[str(island_id)]
        distances, indices = tree.query(coords[pos], k=min(len(ordered_ids), 4))
        dists = np.atleast_1d(distances)
        idxs = np.atleast_1d(indices)
        nearest_gid: str | None = None
        for dist_val, nbr_idx in zip(dists, idxs, strict=True):
            cand = str(ordered_ids[int(nbr_idx)])
            if cand != str(island_id) and math.isfinite(float(dist_val)):
                nearest_gid = cand
                break
        if nearest_gid is None:
            raise AnalysisPreconditionFailedError(
                f"No fue posible encontrar un vecino knn1 válido para la isla '{island_id}'."
            )
        if nearest_gid not in neighbors[str(island_id)]:
            neighbors[str(island_id)].append(nearest_gid)
        if str(island_id) not in neighbors[nearest_gid]:
            neighbors[nearest_gid].append(str(island_id))
        links[str(island_id)] = nearest_gid

    repaired = W(neighbors, id_order=list(ordered_ids), silence_warnings=True)
    return repaired, links


def prepare_weights(
    unit_ids: Sequence[str],
    spec: WeightsSpec | None = None,
    *,
    weights: W | None = None,
    gal_text: str | None = None,
    gdf: gpd.GeoDataFrame | None = None,
    geo_id_col: str = "geo_id",
    lon_lat_by_id: dict[str, tuple[float, float]] | None = None,
) -> PreparedWeights:
    """Obtiene, alinea y aplica política de islas y estandarización sobre W [SPEC-04 §2]."""
    cfg = spec or WeightsSpec()
    ordered_ids = [str(gid) for gid in unit_ids]
    if len(set(ordered_ids)) != len(ordered_ids):
        raise AnalysisPreconditionFailedError(
            "Existen `geo_id` duplicados en los datos espaciales."
        )

    if weights is not None:
        base_w = weights
        weights_type = cfg.type
    elif gal_text is not None:
        base_w = parse_gal_text(gal_text)
        weights_type = "gal" if cfg.type == "queen" else cfg.type
    elif gdf is not None:
        base_w = build_weights_from_geodataframe(gdf, cfg, geo_id_col=geo_id_col)
        weights_type = cfg.type
    elif lon_lat_by_id is not None and cfg.type in {"knn", "distance_band"}:
        coords_only = _to_metric_points(
            gdf=None,
            geo_id_col=geo_id_col,
            lon_lat_by_id=lon_lat_by_id,
            ordered_ids=ordered_ids,
        )
        if coords_only is None:
            raise AnalysisPreconditionFailedError(
                "Faltan coordenadas (lon, lat) válidas para construir pesos espaciales."
            )
        if cfg.type == "knn":
            base_w = KNN(
                coords_only,
                k=min(cfg.k, max(1, len(ordered_ids) - 1)),
                ids=ordered_ids,
                silence_warnings=True,
            )
        else:
            if cfg.distance_km is None:
                raise AnalysisPreconditionFailedError(
                    "El tipo de pesos 'distance_band' requiere especificar 'distance_km'."
                )
            base_w = DistanceBand(
                coords_only,
                threshold=cfg.distance_km * 1000.0,
                ids=ordered_ids,
                binary=True,
                silence_warnings=True,
            )
        weights_type = cfg.type
    else:
        raise AnalysisPreconditionFailedError(
            "Debe proveerse una matriz `weights`, texto `gal_text`, `GeoDataFrame`, "
            "o coordenadas (lon, lat) para construir pesos espaciales."
        )

    aligned_w = _clone_and_align_w(base_w, ordered_ids)
    island_ids = [str(gid) for gid in aligned_w.islands]
    n_islands_initial = len(island_ids)
    dropped_ids: list[str] = []
    knn1_links: dict[str, str] = {}
    kept_ids = list(ordered_ids)
    working_w = aligned_w

    if n_islands_initial > 0:
        if cfg.islands_policy == "drop":
            island_set = set(island_ids)
            dropped_ids = list(island_ids)
            kept_ids = [gid for gid in ordered_ids if gid not in island_set]
            if not kept_ids:
                raise AnalysisPreconditionFailedError(
                    "Todas las unidades son islas bajo la matriz especificada."
                )
            working_w = _clone_and_align_w(aligned_w, kept_ids)
        else:
            coords = _to_metric_points(
                gdf=gdf,
                geo_id_col=geo_id_col,
                lon_lat_by_id=lon_lat_by_id,
                ordered_ids=ordered_ids,
            )
            if coords is None:
                raise AnalysisPreconditionFailedError(
                    f"Se detectaron {n_islands_initial} isla(s) espaciales pero faltan geometrías "
                    "o coordenadas (lon, lat) para aplicar islands_policy='knn1'."
                )
            working_w, knn1_links = _connect_islands_knn1(aligned_w, ordered_ids, coords)

    working_w.transform = cfg.transformation
    n_islands_final = len(working_w.islands)
    provenance = SpatialWeightsProvenance(
        type=weights_type,
        islands_policy=cfg.islands_policy,
        n_islands=n_islands_initial,
    )
    return PreparedWeights(
        w=working_w,
        kept_ids=kept_ids,
        dropped_ids=dropped_ids,
        island_ids=island_ids,
        knn1_links=knn1_links,
        n_islands_initial=n_islands_initial,
        n_islands_final=n_islands_final,
        weights_type=weights_type,
        islands_policy=cfg.islands_policy,
        provenance=provenance,
    )
