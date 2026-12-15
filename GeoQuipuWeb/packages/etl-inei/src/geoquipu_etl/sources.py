"""Carga de manifiestos de fuentes INEI (`sources/*.yml`) y cifras control (`control/*.csv`)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import polars as pl
import yaml
from pydantic import BaseModel, ConfigDict, Field


class DatasetSourceSpec(BaseModel):
    """Especificación declarativa de una fuente oficial del INEI (`sources/<dataset_id>.yml`)."""

    model_config = ConfigDict(extra="allow")

    dataset_id: str
    nombre: str
    hito: str
    dataset_kind: str = "censo"
    canal: str
    canal_alternativo: str | None = None
    url: str
    encoding: str = "utf-8"
    licencia_texto: str
    entidades: list[str] = Field(default_factory=list)
    entidades_redatam_raw: list[str] = Field(default_factory=list)
    cifras_control: dict[str, Any] = Field(default_factory=dict)
    codigo_manzana_longitud: int | None = None


def get_etl_assets_root() -> Path:
    """Localiza el directorio raíz de `packages/etl-inei` (con `sources/` y `control/`)."""
    package_root = Path(__file__).resolve().parents[2]
    if (package_root / "sources").is_dir():
        return package_root

    for candidate in (
        Path.cwd() / "packages" / "etl-inei",
        Path("/workspace/packages/etl-inei"),
    ):
        if (candidate / "sources").is_dir():
            return candidate

    raise FileNotFoundError(
        "No se encontró el directorio 'sources/' de geoquipu-etl en el entorno actual."
    )


def load_source_spec(dataset_id: str, *, assets_root: Path | None = None) -> DatasetSourceSpec:
    """Lee y valida el archivo YAML de fuente para un `dataset_id`."""
    root = assets_root or get_etl_assets_root()
    yml_path = root / "sources" / f"{dataset_id}.yml"
    if not yml_path.is_file():
        raise FileNotFoundError(
            f"No existe especificación de fuente para '{dataset_id}': {yml_path}"
        )
    raw = yaml.safe_load(yml_path.read_text(encoding="utf-8"))
    return DatasetSourceSpec.model_validate(raw)


def load_control_distritos(
    dataset_id: str,
    *,
    ccdd_filter: str | None = None,
    assets_root: Path | None = None,
) -> pl.DataFrame:
    """Lee `control/<dataset_id>_distritos.csv` preservando `ubigeo_inei` como texto."""
    root = assets_root or get_etl_assets_root()
    csv_path = root / "control" / f"{dataset_id}_distritos.csv"
    if not csv_path.is_file():
        raise FileNotFoundError(
            f"No existe archivo de control distrital para '{dataset_id}': {csv_path}"
        )

    df = pl.read_csv(
        csv_path,
        schema_overrides={
            "dataset_id": pl.String,
            "geo_level": pl.String,
            "ubigeo_inei": pl.String,
            "nombre": pl.String,
            "viviendas_empadronadas": pl.Int64,
            "hogares": pl.Int64,
            "poblacion_censada": pl.Int64,
            "fuente": pl.String,
        },
        encoding="utf8",
    )
    if ccdd_filter is not None:
        df = df.filter(pl.col("ubigeo_inei").str.starts_with(ccdd_filter))
    return df


def load_control_totales(
    dataset_id: str,
    *,
    assets_root: Path | None = None,
) -> pl.DataFrame:
    """Lee `control/<dataset_id>_totales.csv` preservando `codigo` territorial como texto."""
    root = assets_root or get_etl_assets_root()
    csv_path = root / "control" / f"{dataset_id}_totales.csv"
    if not csv_path.is_file():
        raise FileNotFoundError(
            f"No existe archivo de control departamental para '{dataset_id}': {csv_path}"
        )

    return pl.read_csv(
        csv_path,
        schema_overrides={
            "dataset_id": pl.String,
            "geo_level": pl.String,
            "codigo": pl.String,
            "nombre": pl.String,
            "viviendas_empadronadas": pl.Int64,
            "hogares": pl.Int64,
            "poblacion_censada": pl.Int64,
            "fuente": pl.String,
        },
        encoding="utf8",
    )
