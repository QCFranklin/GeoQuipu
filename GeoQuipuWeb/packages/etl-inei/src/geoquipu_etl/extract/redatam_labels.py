"""Exportación CLI Open REDATAM y construcción del diccionario `codigos_variables`."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import polars as pl

from geoquipu_etl.contracts import CODIGOS_VARIABLES_SCHEMA, validate_contract
from geoquipu_etl.extract.common import (
    classify_missing_category,
    infer_universe_from_label,
    normalize_column_name,
)

_CATS_KEY_TO_TABLE: dict[str, tuple[str, str]] = {
    "VIV": ("viviendas", "Viviendas empadronadas"),
    "HOG": ("hogares", "Hogares particulares"),
    "POB": ("personas", "Población censada"),
}

ENTITY_ALIASES: dict[str, str] = {
    "vivienda": "viviendas",
    "viv": "viviendas",
    "viviendas": "viviendas",
    "hogar": "hogares",
    "hog": "hogares",
    "hogares": "hogares",
    "poblacio": "personas",
    "poblacion": "personas",
    "pob": "personas",
    "persona": "personas",
    "personas": "personas",
    "distrito": "distrito",
    "dist": "distrito",
    "provinci": "provincia",
    "provincia": "provincia",
    "departam": "departamento",
    "departamento": "departamento",
}


def run_open_redatam_cli(
    dic_path: Path,
    output_csv_dir: Path,
    *,
    cli_bin: str = "redatam",
    timeout_s: int = 1800,
) -> Path:
    """Ejecuta la CLI Open REDATAM (`redatam <dic> <salida>`) para exportar entidades a CSV."""
    resolved_dic = dic_path.resolve()
    if not resolved_dic.is_file():
        raise FileNotFoundError(f"No existe el archivo diccionario REDATAM: {dic_path}")

    resolved_bin = shutil.which(cli_bin)
    if resolved_bin is None:
        raise FileNotFoundError(
            f"No se encontró el binario '{cli_bin}' en PATH. "
            "Ejecuta la extracción REDATAM binaria dentro del contenedor ETL Linux."
        )

    resolved_out = output_csv_dir.resolve()
    resolved_out.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [resolved_bin, str(resolved_dic), str(resolved_out)],
        cwd=str(resolved_dic.parent),
        capture_output=True,
        text=True,
        timeout=timeout_s,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"Open REDATAM falló (código {proc.returncode}) sobre {resolved_dic}: "
            f"{proc.stderr.strip() or proc.stdout.strip()}"
        )
    return output_csv_dir


def build_codigos_variables_from_cats(
    dataset_id: str,
    cats_path: Path,
) -> pl.DataFrame:
    """Construye `codigos_variables` (`SPEC-01 §5`) desde `cats_YYYY.json` del WebServer INEI."""
    raw = json.loads(cats_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Formato inesperado en {cats_path}: se esperaba objeto JSON por entidad.")

    rows: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str, str, str]] = set()

    for entity_key, var_list in raw.items():
        if entity_key not in _CATS_KEY_TO_TABLE:
            continue
        tabla, default_universe = _CATS_KEY_TO_TABLE[entity_key]
        for var_meta in var_list:
            nombre_var = normalize_column_name(str(var_meta["nombre"]))
            rotulo = str(var_meta.get("rotulo") or "").strip()
            capitulo = str(var_meta.get("grupo") or "").strip()
            rango = str(var_meta.get("rango") or "").strip()
            universo = infer_universe_from_label(rotulo, default_universe)
            categorias = var_meta.get("categorias") or []

            if not categorias:
                key = (dataset_id, tabla, nombre_var, "__continuo__")
                if key not in seen_keys:
                    seen_keys.add(key)
                    etiqueta = (
                        f"Variable numérica/continua (rango: {rango})"
                        if rango
                        else "Variable numérica/continua"
                    )
                    rows.append(
                        {
                            "dataset_id": dataset_id,
                            "tabla": tabla,
                            "capitulo_inei": capitulo,
                            "nombre_variable": nombre_var,
                            "descripcion_variable": rotulo,
                            "valor_codigo": "__continuo__",
                            "etiqueta_categoria": etiqueta,
                            "universo_aplicacion": universo,
                            "es_valor_perdido": False,
                        }
                    )
                continue

            for cat in categorias:
                valor_codigo = str(cat[0]).strip()
                etiqueta_cat = str(cat[1]).strip()
                key = (dataset_id, tabla, nombre_var, valor_codigo)
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                rows.append(
                    {
                        "dataset_id": dataset_id,
                        "tabla": tabla,
                        "capitulo_inei": capitulo,
                        "nombre_variable": nombre_var,
                        "descripcion_variable": rotulo,
                        "valor_codigo": valor_codigo,
                        "etiqueta_categoria": etiqueta_cat,
                        "universo_aplicacion": universo,
                        "es_valor_perdido": classify_missing_category(etiqueta_cat),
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


def build_codigos_variables_from_redatam_labels(
    dataset_id: str,
    labels_dir: Path,
) -> pl.DataFrame:
    """Construye `codigos_variables` desde `Labels/<Entidad>-*.csv` generados por Open REDATAM."""
    if not labels_dir.is_dir():
        raise FileNotFoundError(f"No existe el directorio Labels de Open REDATAM: {labels_dir}")

    rows: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str, str, str]] = set()

    for var_file in sorted(labels_dir.glob("*-VARIABLES.csv")):
        entity_raw = var_file.name.removesuffix("-VARIABLES.csv")
        tabla = ENTITY_ALIASES.get(entity_raw.lower())
        if tabla not in {"viviendas", "hogares", "personas"}:
            continue
        default_universe = {
            "viviendas": "Viviendas empadronadas",
            "hogares": "Hogares particulares",
            "personas": "Población censada",
        }[tabla]

        var_df = pl.read_csv(
            var_file,
            separator=";",
            schema_overrides={"variable": pl.String, "label": pl.String},
            encoding="utf8-lossy",
        )
        for rec in var_df.iter_rows(named=True):
            raw_var = str(rec["variable"] or "").strip()
            if not raw_var or raw_var.endswith("_REF_ID"):
                continue
            nombre_var = normalize_column_name(raw_var)
            descripcion = str(rec["label"] or "").strip()
            universo = infer_universe_from_label(descripcion, default_universe)
            labels_file = labels_dir / f"{entity_raw}-{raw_var}-LABELS.csv"
            if labels_file.is_file():
                lbl_df = pl.read_csv(
                    labels_file,
                    separator=";",
                    schema_overrides={raw_var: pl.String, "label": pl.String},
                    encoding="utf8-lossy",
                )
                for lbl_rec in lbl_df.iter_rows(named=True):
                    code = str(lbl_rec.get(raw_var) or "").strip()
                    label = str(lbl_rec.get("label") or "").strip()
                    if not code:
                        continue
                    key = (dataset_id, tabla, nombre_var, code)
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)
                    rows.append(
                        {
                            "dataset_id": dataset_id,
                            "tabla": tabla,
                            "capitulo_inei": "",
                            "nombre_variable": nombre_var,
                            "descripcion_variable": descripcion,
                            "valor_codigo": code,
                            "etiqueta_categoria": label,
                            "universo_aplicacion": universo,
                            "es_valor_perdido": classify_missing_category(label),
                        }
                    )
            else:
                key = (dataset_id, tabla, nombre_var, "__continuo__")
                if key not in seen_keys:
                    seen_keys.add(key)
                    rows.append(
                        {
                            "dataset_id": dataset_id,
                            "tabla": tabla,
                            "capitulo_inei": "",
                            "nombre_variable": nombre_var,
                            "descripcion_variable": descripcion,
                            "valor_codigo": "__continuo__",
                            "etiqueta_categoria": "Variable numérica/continua",
                            "universo_aplicacion": universo,
                            "es_valor_perdido": False,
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
