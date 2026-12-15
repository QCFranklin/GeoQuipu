"""Motor declarativo de columnas derivadas `d_*` desde `derived/<dataset_id>.yml`."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import polars as pl
import yaml
from pydantic import BaseModel, Field

from geoquipu_etl.sources import get_etl_assets_root


class DerivedColumnSpec(BaseModel):
    """Definición declarativa de una columna derivada `d_*`."""

    column: str
    op: Literal["map", "isin_int", "gte_int", "age_quinquenal", "age_functional", "literacy_15m"]
    source: str | None = None
    mapping: dict[str, str] = Field(default_factory=dict)
    default: str = "desconocido"
    values: list[int] = Field(default_factory=list)
    threshold: int | None = None
    age_col: str | None = None
    lit_col: str | None = None
    yes_values: list[int] = Field(default_factory=list)
    no_values: list[int] = Field(default_factory=list)
    dtype: Literal["string", "bool"] = "string"


class DerivedDatasetSpec(BaseModel):
    """Reglas de derivación `d_*` por tabla de microdatos para un `dataset_id`."""

    dataset_id: str
    tablas: dict[str, list[DerivedColumnSpec]] = Field(default_factory=dict)


def load_derived_rules(
    dataset_id: str,
    *,
    assets_root: Path | None = None,
) -> DerivedDatasetSpec:
    """Carga `derived/<dataset_id>.yml` para generar columnas `d_*` estándar."""
    root = assets_root or get_etl_assets_root()
    yml_path = root / "derived" / f"{dataset_id}.yml"
    if not yml_path.is_file():
        raise FileNotFoundError(
            f"No existe configuración de columnas derivadas para '{dataset_id}': {yml_path}"
        )
    raw: Any = yaml.safe_load(yml_path.read_text(encoding="utf-8"))
    return DerivedDatasetSpec.model_validate(raw)


def _as_int_expr(col_name: str) -> pl.Expr:
    return pl.col(col_name).cast(pl.String).str.strip_chars().cast(pl.Int64, strict=False)


def _age_quinquenal_expr(age_col: str) -> pl.Expr:
    age = _as_int_expr(age_col)
    expr: Any = pl.when(age.is_null() | (age < 0)).then(pl.lit("desconocido"))
    for start in range(0, 80, 5):
        end = start + 4
        label = f"{start:02d}-{end:02d}"
        expr = expr.when((age >= start) & (age <= end)).then(pl.lit(label))
    return expr.when(age >= 80).then(pl.lit("80+")).otherwise(pl.lit("desconocido"))


def _age_functional_expr(age_col: str) -> pl.Expr:
    age = _as_int_expr(age_col)
    return (
        pl.when(age.is_null() | (age < 0))
        .then(pl.lit("desconocido"))
        .when(age <= 14)
        .then(pl.lit("00-14"))
        .when(age <= 64)
        .then(pl.lit("15-64"))
        .otherwise(pl.lit("65+"))
    )


def _build_rule_expr(rule: DerivedColumnSpec, available_cols: set[str]) -> pl.Expr | None:
    if rule.op == "map":
        if not rule.source or rule.source not in available_cols:
            return None
        code_str = pl.col(rule.source).cast(pl.String).str.strip_chars()
        return code_str.replace_strict(rule.mapping, default=rule.default).alias(rule.column)

    if rule.op == "isin_int":
        if not rule.source or rule.source not in available_cols:
            return None
        return _as_int_expr(rule.source).is_in(rule.values).fill_null(False).alias(rule.column)

    if rule.op == "gte_int":
        if not rule.source or rule.source not in available_cols or rule.threshold is None:
            return None
        return (_as_int_expr(rule.source) >= rule.threshold).fill_null(False).alias(rule.column)

    if rule.op == "age_quinquenal":
        if not rule.source or rule.source not in available_cols:
            return None
        return _age_quinquenal_expr(rule.source).alias(rule.column)

    if rule.op == "age_functional":
        if not rule.source or rule.source not in available_cols:
            return None
        return _age_functional_expr(rule.source).alias(rule.column)

    if rule.op == "literacy_15m":
        if (
            not rule.age_col
            or not rule.lit_col
            or rule.age_col not in available_cols
            or rule.lit_col not in available_cols
        ):
            return None
        age = _as_int_expr(rule.age_col)
        lit_val = _as_int_expr(rule.lit_col)
        return (
            pl.when(age >= 15)
            .then(
                pl.when(lit_val.is_in(rule.yes_values))
                .then(pl.lit(True))
                .when(lit_val.is_in(rule.no_values))
                .then(pl.lit(False))
                .otherwise(pl.lit(None, dtype=pl.Boolean))
            )
            .otherwise(pl.lit(None, dtype=pl.Boolean))
            .alias(rule.column)
        )

    return None


def apply_derived_columns(
    df: pl.DataFrame,
    tabla: str,
    dataset_id: str,
    *,
    rules_spec: DerivedDatasetSpec | None = None,
    assets_root: Path | None = None,
) -> pl.DataFrame:
    """Agrega las columnas `d_*` aplicables a `tabla` según `derived/<dataset_id>.yml`."""
    spec = rules_spec or load_derived_rules(dataset_id, assets_root=assets_root)
    rules = spec.tablas.get(tabla, [])
    if not rules:
        return df

    available_cols = set(df.columns)
    exprs = [
        expr for rule in rules if (expr := _build_rule_expr(rule, available_cols)) is not None
    ]
    if not exprs:
        return df
    return df.with_columns(exprs)
