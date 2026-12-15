"""Preparación, validación de datos, pesos y procedencia para análisis espacial [SPEC-04 §2]."""

from __future__ import annotations

import math
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, cast

import geopandas as gpd
import numpy as np
import pandas as pd
import polars as pl
from libpysal.weights import W

from geoquipu_core import (
    AnalysisContext,
    AnalysisPreconditionFailedError,
    AnalysisProvenance,
)
from geoquipu_stats_spatial.cost import estimate_spatial_cost
from geoquipu_stats_spatial.weights import PreparedWeights, WeightsSpec, prepare_weights

MIN_SPATIAL_UNITS = 30
SpatialInput = gpd.GeoDataFrame | pl.DataFrame | Sequence[Mapping[str, object]]
ClusterLabel = Literal["NS", "HH", "LH", "LL", "HL"]

QUADRANT_LABELS: dict[int, ClusterLabel] = {
    0: "NS",
    1: "HH",
    2: "LH",
    3: "LL",
    4: "HL",
}
MORAN_RNG_LOCK = threading.Lock()


@dataclass(slots=True)
class SpatialUnitRecord:
    """Unidad territorial validada para autocorrelación espacial."""

    geo_id: str
    nombre: str | None
    value: float


@dataclass(slots=True)
class PreparedSpatialContext:
    """Contexto listo tras filtrar suprimidos, nulos e islas espaciales."""

    records: list[SpatialUnitRecord]
    values_array: np.ndarray
    prepared_weights: PreparedWeights
    n_input_units: int
    n_suppressed: int
    n_excluded: int
    lon_lat_by_id: dict[str, tuple[float, float]] | None
    warnings: list[str]


def _extract_rows_from_input(
    data: SpatialInput,
) -> tuple[list[dict[str, object]], gpd.GeoDataFrame | None]:
    if isinstance(data, gpd.GeoDataFrame):
        non_geom_cols = [c for c in data.columns if c != data.geometry.name]
        plain_df = pd.DataFrame(data[non_geom_cols])
        rows = [
            {str(k): v for k, v in row.items()}
            for row in plain_df.itertuples(index=False, name=None)
            for row in [dict(zip(non_geom_cols, row, strict=True))]
        ]
        return rows, data
    if isinstance(data, pl.DataFrame):
        return [{str(k): v for k, v in row.items()} for row in data.iter_rows(named=True)], None
    return [{str(k): v for k, v in dict(row).items()} for row in data], None


def scatter_quadrant(z_val: float, wz_val: float) -> Literal[1, 2, 3, 4]:
    """Devuelve el cuadrante de dispersión de Moran (1..4)."""
    if z_val >= 0.0:
        return 1 if wz_val >= 0.0 else 4
    return 2 if wz_val >= 0.0 else 3


def prepare_spatial_analysis(
    data: SpatialInput,
    *,
    geo_id_col: str,
    value_col: str,
    name_col: str | None,
    den_col: str | None,
    lon_col: str | None,
    lat_col: str | None,
    weights_spec: WeightsSpec,
    gal_text: str | None,
    context: AnalysisContext,
    operation: Literal["moran_global", "lisa_local"],
) -> PreparedSpatialContext:
    """Normaliza filas, construye matriz de pesos y valida precondiciones espaciales."""
    raw_rows, gdf = _extract_rows_from_input(data)
    if not raw_rows:
        raise AnalysisPreconditionFailedError("No se recibieron unidades espaciales para analizar.")

    sample_cols = set(raw_rows[0].keys())
    for required in (geo_id_col, value_col):
        if required not in sample_cols:
            raise AnalysisPreconditionFailedError(
                f"Falta la columna requerida '{required}' en los datos de entrada."
            )

    has_name = bool(name_col and name_col in sample_cols)
    has_den = bool(den_col and den_col in sample_cols)
    has_lon_lat = bool(lon_col and lat_col and lon_col in sample_cols and lat_col in sample_cols)

    seen_ids: set[str] = set()
    valid_by_id: dict[str, SpatialUnitRecord] = {}
    lon_lat_by_id: dict[str, tuple[float, float]] = {}
    n_suppressed = 0
    n_excluded = 0

    for row in raw_rows:
        geo_id = str(row[geo_id_col])
        if geo_id in seen_ids:
            raise AnalysisPreconditionFailedError(
                f"Identificador espacial duplicado en entrada: '{geo_id}'."
            )
        seen_ids.add(geo_id)

        raw_name = row.get(name_col) if has_name and name_col is not None else None
        nombre = str(raw_name) if raw_name is not None else None

        if has_den and den_col is not None:
            raw_den = row.get(den_col)
            if raw_den is None:
                n_suppressed += 1
                n_excluded += 1
                continue
            den_num = float(cast(float | int | str, raw_den))
            if not math.isfinite(den_num) or den_num <= 0.0:
                n_suppressed += 1
                n_excluded += 1
                continue
            if round(den_num) < context.min_cell:
                n_suppressed += 1
                continue

        raw_val = row.get(value_col)
        if raw_val is None:
            n_excluded += 1
            continue
        val_float = float(cast(float | int | str, raw_val))
        if not math.isfinite(val_float):
            n_excluded += 1
            continue

        valid_by_id[geo_id] = SpatialUnitRecord(geo_id=geo_id, nombre=nombre, value=val_float)

        if has_lon_lat and lon_col is not None and lat_col is not None:
            raw_lon = row.get(lon_col)
            raw_lat = row.get(lat_col)
            if raw_lon is not None and raw_lat is not None:
                lon_f = float(cast(float | int | str, raw_lon))
                lat_f = float(cast(float | int | str, raw_lat))
                if math.isfinite(lon_f) and math.isfinite(lat_f):
                    lon_lat_by_id[geo_id] = (lon_f, lat_f)

    unit_ids = list(valid_by_id.keys())
    if len(unit_ids) < MIN_SPATIAL_UNITS:
        raise AnalysisPreconditionFailedError(
            f"La operación '{operation}' requiere al menos {MIN_SPATIAL_UNITS} unidades "
            f"espaciales válidas; solo hay {len(unit_ids)}."
        )

    preloaded_w = context.weights if isinstance(context.weights, W) else None
    coords_map = lon_lat_by_id if len(lon_lat_by_id) == len(unit_ids) else None

    prepared = prepare_weights(
        unit_ids,
        weights_spec,
        weights=preloaded_w,
        gal_text=gal_text,
        gdf=gdf,
        geo_id_col=geo_id_col,
        lon_lat_by_id=coords_map,
    )

    kept_records = [valid_by_id[gid] for gid in prepared.kept_ids]
    if len(kept_records) < MIN_SPATIAL_UNITS:
        raise AnalysisPreconditionFailedError(
            f"Tras aplicar la política de islas '{prepared.islands_policy}' quedan "
            f"{len(kept_records)} unidades válidas, debajo del mínimo ({MIN_SPATIAL_UNITS})."
        )

    values_array = np.array([rec.value for rec in kept_records], dtype=float)
    if float(np.std(values_array)) == 0.0:
        raise AnalysisPreconditionFailedError(
            "No es posible calcular autocorrelación espacial cuando todos los valores "
            "válidos son idénticos (varianza cero)."
        )

    estimate_spatial_cost(operation, len(kept_records))

    warnings: list[str] = []
    if n_suppressed > 0:
        warnings.append(
            f"{n_suppressed} unidad(es) fueron excluidas del análisis espacial por secreto "
            f"estadístico (denominador nulo o < {context.min_cell})."
        )
    if n_excluded > 0:
        warnings.append(
            f"{n_excluded} unidad(es) fueron excluidas por presentar valores faltantes "
            "o no finitos."
        )
    if prepared.n_islands_initial > 0:
        if prepared.islands_policy == "knn1":
            warnings.append(
                f"Se detectaron {prepared.n_islands_initial} isla(s) espaciales; "
                "se conectaron simétricamente con su vecino más cercano (knn1)."
            )
        else:
            warnings.append(
                f"Se detectaron y excluyeron {prepared.n_islands_initial} isla(s) espaciales "
                "según islands_policy='drop'."
            )
    warnings.append(
        "Falacia ecológica: las asociaciones territoriales agregadas no deben inferirse "
        "directamente a nivel individual."
    )
    warnings.append(
        f"MAUP: los resultados dependen de la zonificación utilizada ({context.geo_level})."
    )

    return PreparedSpatialContext(
        records=kept_records,
        values_array=values_array,
        prepared_weights=prepared,
        n_input_units=len(raw_rows),
        n_suppressed=n_suppressed,
        n_excluded=n_excluded,
        lon_lat_by_id=coords_map,
        warnings=warnings,
    )


def build_spatial_provenance(
    *,
    context: AnalysisContext,
    prep: PreparedSpatialContext,
    methods: list[str],
    seed: int,
    warnings: list[str],
    execution_ms: int,
) -> AnalysisProvenance:
    """Construye el registro `AnalysisProvenance` para resultados espaciales."""
    return AnalysisProvenance(
        release_id=context.release_id,
        catalog_version=context.catalog_version,
        dataset_id=context.dataset_id,
        comparison_dataset_id=context.comparison_dataset_id,
        metric_id=context.metric_id,
        metric_version=context.metric_version,
        geo_level=context.geo_level,
        territory_scope=context.territory_scope,
        source_table=context.source_table,
        n_units=prep.n_input_units,
        n_units_suppressed=prep.n_suppressed,
        n_observations_valid=len(prep.records),
        n_excluded_or_missing=prep.n_excluded + len(prep.prepared_weights.dropped_ids),
        harmonization=context.harmonization,
        statistical_methods=methods,
        spatial_weights=prep.prepared_weights.provenance,
        random_seed=seed,
        warnings=list(warnings),
        citation=context.citation,
        execution_ms=max(0, execution_ms),
    )
