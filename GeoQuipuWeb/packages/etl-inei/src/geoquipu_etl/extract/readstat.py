"""Extractor por bloques para archivos SPSS (`.sav`) y Stata (`.dta`) con `pyreadstat`."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import polars as pl
import pyreadstat

from geoquipu_etl.contracts import (
    CODIGOS_VARIABLES_SCHEMA,
    ContractValidationError,
    assert_code_columns_string,
    get_microdata_schema,
    validate_contract,
)
from geoquipu_etl.extract.common import (
    DEFAULT_CODE_WIDTHS,
    classify_missing_category,
    force_string_code_columns,
    normalize_column_name,
    normalize_column_names,
)


def _select_reader(file_path: Path) -> Callable[..., tuple[Any, Any]]:
    suffix = file_path.suffix.lower()
    if suffix in {".sav", ".zsav"}:
        return pyreadstat.read_sav
    if suffix == ".dta":
        return pyreadstat.read_dta
    raise ValueError(f"Extensión no soportada por readstat: {file_path.suffix!r} ({file_path})")


def build_codigos_variables_from_readstat_meta(
    dataset_id: str,
    tabla: str,
    meta: Any,
    *,
    universo_default: str = "Muestra / registro del operativo",
) -> pl.DataFrame:
    """Construye `codigos_variables` (`SPEC-01 §5`) desde metadatos SPSS/Stata de `pyreadstat`."""
    var_labels: dict[str, str] = dict(getattr(meta, "column_names_to_labels", {}) or {})
    val_labels: dict[str, dict[Any, str]] = dict(getattr(meta, "variable_value_labels", {}) or {})
    col_names: list[str] = list(getattr(meta, "column_names", []) or [])

    rows: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str, str, str]] = set()

    for raw_col in col_names:
        nombre_var = normalize_column_name(raw_col)
        desc = str(var_labels.get(raw_col) or "").strip()
        cats = val_labels.get(raw_col)

        if not cats:
            key = (dataset_id, tabla, nombre_var, "__continuo__")
            if key not in seen_keys:
                seen_keys.add(key)
                rows.append(
                    {
                        "dataset_id": dataset_id,
                        "tabla": tabla,
                        "capitulo_inei": "",
                        "nombre_variable": nombre_var,
                        "descripcion_variable": desc,
                        "valor_codigo": "__continuo__",
                        "etiqueta_categoria": "Variable numérica/texto sin catálogo cerrado",
                        "universo_aplicacion": universo_default,
                        "es_valor_perdido": False,
                    }
                )
            continue

        for code_raw, cat_label in cats.items():
            if isinstance(code_raw, float) and code_raw.is_integer():
                code_str = str(int(code_raw))
            else:
                code_str = str(code_raw).strip()
            if not code_str:
                continue
            label_str = str(cat_label).strip()
            key = (dataset_id, tabla, nombre_var, code_str)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            rows.append(
                {
                    "dataset_id": dataset_id,
                    "tabla": tabla,
                    "capitulo_inei": "",
                    "nombre_variable": nombre_var,
                    "descripcion_variable": desc,
                    "valor_codigo": code_str,
                    "etiqueta_categoria": label_str,
                    "universo_aplicacion": universo_default,
                    "es_valor_perdido": classify_missing_category(label_str),
                }
            )

    df = pl.DataFrame(
        rows,
        schema={
            "dataset_id": pl.String,
            "tabla": pl.String,
            "capitulo_inei": pl.String,
            "nombre_variable": pl.String,
            "descripcion_variable": pl.String,
            "valor_codigo": pl.String,
            "etiqueta_categoria": pl.String,
            "universo_aplicacion": pl.String,
            "es_valor_perdido": pl.Boolean,
        },
    )
    return validate_contract(
        df, CODIGOS_VARIABLES_SCHEMA, label=f"codigos_variables ({dataset_id})"
    )


def extract_readstat_file(
    file_path: Path,
    *,
    dataset_id: str,
    tabla: str,
    encoding: str = "cp1252",
    chunk_size: int = 100_000,
    ccdd_filter: str | None = None,
    code_widths: Mapping[str, int] | None = None,
    validate_microdata: bool = True,
    require_code_columns: Sequence[str] = ("ubigeo", "ccdd"),
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Lee un archivo `.sav`/`.dta` por bloques (`ARCH-02 §4`), forzando códigos como texto."""
    if not file_path.is_file():
        raise FileNotFoundError(f"No existe el archivo SPSS/Stata: {file_path}")

    reader = _select_reader(file_path)
    _, meta = reader(
        str(file_path),
        metadataonly=True,
        apply_value_formats=False,
        formats_as_category=False,
        encoding=encoding,
    )
    codigos_df = build_codigos_variables_from_readstat_meta(dataset_id, tabla, meta)

    widths = dict(DEFAULT_CODE_WIDTHS)
    if code_widths:
        widths.update({normalize_column_name(k): v for k, v in code_widths.items()})

    chunks: list[pl.DataFrame] = []
    for chunk_df, _ in pyreadstat.read_file_in_chunks(
        reader,
        str(file_path),
        chunksize=chunk_size,
        apply_value_formats=False,
        formats_as_category=False,
        encoding=encoding,
        output_format="polars",
    ):
        assert isinstance(chunk_df, pl.DataFrame)
        df_chunk = normalize_column_names(chunk_df)
        df_chunk = force_string_code_columns(df_chunk, code_widths=widths)

        if "ubigeo" not in df_chunk.columns and {"ccdd", "ccpp", "ccdi"}.issubset(
            set(df_chunk.columns)
        ):
            df_chunk = df_chunk.with_columns(
                (pl.col("ccdd") + pl.col("ccpp") + pl.col("ccdi")).alias("ubigeo")
            )
        if "ubigeo" in df_chunk.columns and "ccdd" not in df_chunk.columns:
            df_chunk = df_chunk.with_columns(pl.col("ubigeo").str.slice(0, 2).alias("ccdd"))

        if ccdd_filter is not None:
            if "ccdd" not in df_chunk.columns:
                raise ContractValidationError(
                    f"No se puede filtrar por ccdd={ccdd_filter!r} en {file_path.name}: "
                    "falta columna 'ccdd'."
                )
            df_chunk = df_chunk.filter(pl.col("ccdd") == ccdd_filter)

        if df_chunk.height > 0:
            chunks.append(df_chunk)

    if chunks:
        full_df = pl.concat(chunks, how="vertical_relaxed")
    else:
        empty_cols = [normalize_column_name(c) for c in (getattr(meta, "column_names", []) or [])]
        full_df = pl.DataFrame(schema={c: pl.String for c in empty_cols})

    present_codes = [c for c in require_code_columns if c in full_df.columns]
    assert_code_columns_string(full_df, [*present_codes, *widths.keys()])

    if validate_microdata and tabla in {"viviendas", "hogares", "personas"}:
        full_df = validate_contract(
            full_df, get_microdata_schema(tabla), label=f"{dataset_id}.{tabla}"
        )

    return full_df, codigos_df
