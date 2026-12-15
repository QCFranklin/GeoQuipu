"""Utilidades internas compartidas para funciones puras de estadística clásica."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import polars as pl

from geoquipu_core import (
    AnalysisContext,
    AnalysisPreconditionFailedError,
    AnalysisProvenance,
    QualityFlag,
    evaluate_cell_quality,
)

TabularInput = pl.DataFrame | Sequence[Mapping[str, object]]


@dataclass(slots=True)
class ParsedRateRow:
    """Fila de conteos validada y evaluada por secreto estadístico."""

    geo_id: str
    nombre: str | None
    group_id: str
    num: float | None
    den: float | None
    suppressed: bool
    excluded: bool
    flags: list[QualityFlag]


def to_polars_frame(
    data: TabularInput,
    required_cols: Sequence[str],
    *,
    min_rows: int = 1,
) -> pl.DataFrame:
    """Convierte datos tabulares en memoria a Polars y valida columnas requeridas."""
    if isinstance(data, pl.DataFrame):
        frame = data
    else:
        rows = [dict(row) for row in data]
        if len(rows) < min_rows:
            raise AnalysisPreconditionFailedError(
                f"Se requieren al menos {min_rows} filas para ejecutar la operación; "
                f"se recibieron {len(rows)}."
            )
        frame = pl.DataFrame(rows)

    if frame.height < min_rows:
        raise AnalysisPreconditionFailedError(
            f"Se requieren al menos {min_rows} filas para ejecutar la operación; "
            f"se recibieron {frame.height}."
        )

    missing = [col for col in required_cols if col not in frame.columns]
    if missing:
        raise AnalysisPreconditionFailedError(
            f"Faltan columnas requeridas en la tabla de entrada: {', '.join(missing)}."
        )
    return frame


def parse_rate_rows(
    frame: pl.DataFrame,
    *,
    geo_id_col: str,
    name_col: str | None,
    parent_col: str | None,
    num_col: str,
    den_col: str,
    min_cell: int,
) -> list[ParsedRateRow]:
    """Valida numerador/denominador y aplica secreto estadístico a cada fila."""
    resolved_name_col = name_col if name_col and name_col in frame.columns else None
    resolved_parent_col = parent_col if parent_col and parent_col in frame.columns else None
    parsed: list[ParsedRateRow] = []

    for item in frame.iter_rows(named=True):
        geo_id = str(item[geo_id_col])
        raw_name = item.get(resolved_name_col) if resolved_name_col is not None else None
        nombre = str(raw_name) if raw_name is not None else None
        raw_parent = item.get(resolved_parent_col) if resolved_parent_col is not None else None
        group_id = str(raw_parent) if raw_parent is not None else "__global__"

        raw_num = item[num_col]
        raw_den = item[den_col]
        if raw_num is None or raw_den is None:
            parsed.append(
                ParsedRateRow(
                    geo_id=geo_id,
                    nombre=nombre,
                    group_id=group_id,
                    num=None,
                    den=None,
                    suppressed=True,
                    excluded=True,
                    flags=[QualityFlag.SUPPRESSED],
                )
            )
            continue

        num_val = float(raw_num)
        den_val = float(raw_den)
        if not (math.isfinite(num_val) and math.isfinite(den_val)):
            raise AnalysisPreconditionFailedError(
                f"Valores no finitos en '{geo_id}': num={raw_num}, den={raw_den}."
            )
        if den_val < 0.0 or num_val < 0.0 or num_val > den_val + 1e-9:
            raise AnalysisPreconditionFailedError(
                f"Valores inválidos para proporción en '{geo_id}': "
                f"num={num_val}, den={den_val} (se requiere 0 <= num <= den)."
            )

        if den_val == 0.0:
            parsed.append(
                ParsedRateRow(
                    geo_id=geo_id,
                    nombre=nombre,
                    group_id=group_id,
                    num=None,
                    den=None,
                    suppressed=True,
                    excluded=True,
                    flags=[QualityFlag.SUPPRESSED],
                )
            )
            continue

        suppressed, flags = evaluate_cell_quality(round(den_val), min_cell=min_cell)
        if suppressed:
            parsed.append(
                ParsedRateRow(
                    geo_id=geo_id,
                    nombre=nombre,
                    group_id=group_id,
                    num=None,
                    den=None,
                    suppressed=True,
                    excluded=False,
                    flags=flags,
                )
            )
            continue

        parsed.append(
            ParsedRateRow(
                geo_id=geo_id,
                nombre=nombre,
                group_id=group_id,
                num=min(num_val, den_val),
                den=den_val,
                suppressed=False,
                excluded=False,
                flags=flags,
            )
        )

    return parsed


def build_classic_provenance(
    *,
    context: AnalysisContext,
    methods: list[str],
    n_units: int,
    n_suppressed: int,
    n_observations_valid: int,
    n_excluded: int,
    warnings: list[str],
    execution_ms: int,
) -> AnalysisProvenance:
    """Construye el objeto AnalysisProvenance para operaciones estadísticas clásicas."""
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
        n_units=n_units,
        n_units_suppressed=n_suppressed,
        n_observations_valid=n_observations_valid,
        n_excluded_or_missing=n_excluded,
        harmonization=context.harmonization,
        statistical_methods=methods,
        spatial_weights=None,
        random_seed=context.random_seed,
        warnings=list(warnings),
        citation=context.citation,
        execution_ms=max(0, execution_ms),
    )
