"""Carga de archivos YAML, notas Markdown y diccionarios de variables INEI."""

from __future__ import annotations

import json
import os
from pathlib import Path

import yaml

from geoquipu_core import get_settings
from geoquipu_semantic.schema.models import (
    CensusDatasetSpec,
    MetricCatalogFile,
    MetricCrosswalkFile,
    MetricSpec,
    SemanticCatalog,
)

ENTITY_TO_INEI_TABLE: dict[str, str] = {
    "vivienda": "viviendas",
    "hogar": "hogares",
    "persona": "personas",
}


def default_catalog_dir() -> Path:
    """Resuelve el directorio raíz del catálogo semántico."""
    env_override = os.environ.get("GEOQUIPU_CATALOG_DIR")
    if env_override:
        return Path(env_override)
    return Path(__file__).resolve().parents[2] / "catalog"


def _load_yaml_dict(path: Path) -> dict[str, object]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Se esperaba un objeto YAML en {path}, se recibió {type(raw).__name__}.")
    return raw


def load_catalog(catalog_dir: Path | None = None) -> SemanticCatalog:
    """Carga censos, métricas, notas y correspondencias desde disco."""
    root = catalog_dir or default_catalog_dir()
    if not root.is_dir():
        raise FileNotFoundError(f"No existe el directorio de catálogo: {root}")

    censuses: dict[str, CensusDatasetSpec] = {}
    for path in sorted((root / "censuses").glob("*.yml")):
        spec = CensusDatasetSpec.model_validate(_load_yaml_dict(path))
        if spec.dataset_id in censuses:
            raise ValueError(f"dataset_id duplicado en censuses/: {spec.dataset_id}")
        censuses[spec.dataset_id] = spec

    notes: dict[str, str] = {}
    notes_dir = root / "notes"
    if notes_dir.is_dir():
        for path in sorted(notes_dir.glob("*.md")):
            notes[path.stem] = path.read_text(encoding="utf-8").strip()

    metrics: dict[str, MetricSpec] = {}
    for path in sorted((root / "metrics").glob("*.yml")):
        cat_file = MetricCatalogFile.model_validate(_load_yaml_dict(path))
        for metric in cat_file.metrics:
            if metric.metric_id in metrics:
                raise ValueError(f"metric_id duplicado en metrics/: {metric.metric_id}")
            if metric.domain != cat_file.domain:
                raise ValueError(
                    f"La métrica `{metric.metric_id}` declara dominio `{metric.domain.value}`, "
                    f"pero está en `{path.name}` (dominio `{cat_file.domain.value}`)."
                )
            metrics[metric.metric_id] = metric

    metric_crosswalks: dict[str, MetricCrosswalkFile] = {}
    crosswalks_dir = root / "crosswalks"
    if crosswalks_dir.is_dir():
        for path in sorted(crosswalks_dir.glob("*.yml")):
            cw = MetricCrosswalkFile.model_validate(_load_yaml_dict(path))
            if cw.crosswalk_id in metric_crosswalks:
                raise ValueError(f"crosswalk_id duplicado en crosswalks/: {cw.crosswalk_id}")
            metric_crosswalks[cw.crosswalk_id] = cw

    return SemanticCatalog(
        censuses=censuses,
        metrics=metrics,
        notes=notes,
        metric_crosswalks=metric_crosswalks,
    )


def load_variable_dictionaries(
    catalog_dir: Path | None = None,
    data_dir: Path | None = None,
) -> dict[str, dict[str, set[str]]]:
    """Carga variables válidas por dataset y entidad desde JSON o Parquet INEI."""
    root = catalog_dir or default_catalog_dir()
    resolved_data = data_dir if data_dir is not None else get_settings().geoquipu_data_dir
    result: dict[str, dict[str, set[str]]] = {}

    dict_dir = root / "dictionaries"
    if dict_dir.is_dir():
        for json_path in sorted(dict_dir.glob("*_variables.json")):
            payload = json.loads(json_path.read_text(encoding="utf-8"))
            ds_id = str(payload.get("dataset_id") or json_path.stem.replace("_variables", ""))
            tablas_raw = payload.get("tablas", {})
            ds_tables = result.setdefault(ds_id, {})
            if isinstance(tablas_raw, dict):
                for tbl_name, vars_obj in tablas_raw.items():
                    if isinstance(vars_obj, dict):
                        ds_tables.setdefault(str(tbl_name), set()).update(
                            str(k).strip().lower() for k in vars_obj
                        )

    staging_root = resolved_data / "staging"
    if staging_root.is_dir():
        import polars as pl

        for parquet_path in sorted(staging_root.glob("*/dict/codigos_variables.parquet")):
            ds_id = parquet_path.parents[1].name
            df = pl.read_parquet(parquet_path, columns=["tabla", "nombre_variable"])
            ds_tables = result.setdefault(ds_id, {})
            for row in df.unique().iter_rows(named=True):
                tbl = str(row["tabla"]).strip().lower()
                var_name = str(row["nombre_variable"]).strip().lower()
                ds_tables.setdefault(tbl, set()).add(var_name)

    return result
