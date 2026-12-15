"""Utilidades compartidas de extracción: tipado textual de códigos, normalización y encoding."""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path

import polars as pl

# Anchos oficiales INEI para relleno seguro de ceros a la izquierda cuando la fuente entrega dígitos
DEFAULT_CODE_WIDTHS: dict[str, int] = {
    "ccdd": 2,
    "ccpp": 2,
    "ccdi": 2,
    "codccpp": 4,
    "ubigeo": 6,
    "ubigeo_inei": 6,
    "zona": 5,
    "idccpp": 10,
    "conglome": 6,
    "estrato": 1,
    "vivienda": 3,
    "hogar": 2,
    "codperso": 2,
}

_MISSING_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bno aplica\b", re.IGNORECASE),
    re.compile(r"\bno sabe\s*/\s*no responde\b", re.IGNORECASE),
    re.compile(r"\bns\s*/\s*nr\b", re.IGNORECASE),
    re.compile(r"\bomisi[oó]n\b", re.IGNORECASE),
    re.compile(r"\bignorado\b", re.IGNORECASE),
    re.compile(r"\bsin dato\b", re.IGNORECASE),
    re.compile(r"\bno especificado\s*$", re.IGNORECASE),
)

_SNAKE_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def normalize_column_name(name: str) -> str:
    """Normaliza un nombre de columna a `snake_case` en minúsculas (`CONV-00 §6`)."""
    cleaned = _SNAKE_NON_ALNUM.sub("_", name.strip().lower()).strip("_")
    if not cleaned:
        raise ValueError(f"Nombre de columna inválido tras normalizar: {name!r}.")
    return cleaned


def normalize_column_names(df: pl.DataFrame) -> pl.DataFrame:
    """Renombra todas las columnas de un DataFrame a minúsculas sin colisiones silenciosas."""
    new_names = [normalize_column_name(col) for col in df.columns]
    if len(set(new_names)) != len(new_names):
        raise ValueError(f"Colisión al normalizar nombres de columnas a minúsculas: {new_names}")
    return df.rename(dict(zip(df.columns, new_names, strict=True)))


def force_string_code_columns(
    df: pl.DataFrame,
    code_widths: Mapping[str, int] | None = None,
) -> pl.DataFrame:
    """Convierte columnas de códigos a `pl.String` preservando/rellenando ceros a la izquierda."""
    widths = dict(DEFAULT_CODE_WIDTHS)
    if code_widths:
        widths.update({normalize_column_name(k): v for k, v in code_widths.items()})

    exprs: list[pl.Expr] = []
    for col in df.columns:
        dtype = df.schema[col]
        is_explicit_code = col in widths or col.startswith(("id_", "cod_"))
        if not is_explicit_code:
            continue

        if dtype == pl.String:
            str_expr = pl.col(col).str.strip_chars()
        elif dtype.is_integer():
            str_expr = pl.col(col).cast(pl.String)
        elif dtype.is_float():
            # Evita perder integridad convirtiendo valores no enteros o con sufijo ".0"
            str_expr = pl.col(col).cast(pl.Int64).cast(pl.String)
        else:
            str_expr = pl.col(col).cast(pl.String).str.strip_chars()

        if col in widths and widths[col] > 0:
            width = widths[col]
            str_expr = (
                pl.when(str_expr.is_null() | (str_expr == ""))
                .then(pl.lit(None, dtype=pl.String))
                .otherwise(str_expr.str.zfill(width))
            )

        exprs.append(str_expr.alias(col))

    return df.with_columns(exprs) if exprs else df


def classify_missing_category(label: str) -> bool:
    """Identifica categorías censales de no aplica / omisión / no especificado."""
    text = label.strip()
    if not text:
        return False
    # Evita falsos positivos con respuestas sustantivas como "No sabe leer y escribir"
    return any(pattern.search(text) is not None for pattern in _MISSING_PATTERNS)


def infer_universe_from_label(rotulo: str, default_universe: str) -> str:
    """Extrae el universo de aplicación desde el prefijo del rótulo INEI."""
    text = rotulo.strip()
    if ":" not in text:
        return default_universe

    prefix = text.split(":", maxsplit=1)[0].strip()
    prefix_map = {
        "V": "Viviendas empadronadas",
        "H": "Hogares particulares",
        "P": "Población censada",
        "P3a+": "Población censada de 3 años y más",
        "P5a+": "Población censada de 5 años y más",
        "P12a+": "Población censada de 12 años y más",
        "P14a+": "Población censada de 14 años y más",
        "Pm12a+": "Mujeres censadas de 12 años y más",
    }
    return prefix_map.get(prefix, default_universe)


def write_staging_parquet(df: pl.DataFrame, output_path: Path) -> Path:
    """Escribe un Parquet de staging comprimido con ZSTD nivel 3."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.write_parquet(output_path, compression="zstd", compression_level=3)
    return output_path
