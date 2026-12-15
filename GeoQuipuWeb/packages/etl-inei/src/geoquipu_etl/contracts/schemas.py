"""Esquemas Pandera (`pandera.polars`) para diccionarios, microdatos y cifras de control."""

from __future__ import annotations

from collections.abc import Sequence

import pandera.polars as pa
import polars as pl
from pandera.errors import SchemaError, SchemaErrors


class ContractValidationError(ValueError):
    """Error lanzado cuando una tabla extraída incumple un contrato de calidad."""


CODIGOS_VARIABLES_SCHEMA = pa.DataFrameSchema(
    columns={
        "dataset_id": pa.Column(str, checks=pa.Check.str_length(min_value=1), nullable=False),
        "tabla": pa.Column(
            str,
            checks=pa.Check.str_matches(r"^[a-z][a-z0-9_]*$"),
            nullable=False,
        ),
        "capitulo_inei": pa.Column(str, nullable=False),
        "nombre_variable": pa.Column(
            str,
            checks=pa.Check.str_matches(r"^[a-z][a-z0-9_]*$"),
            nullable=False,
        ),
        "descripcion_variable": pa.Column(str, nullable=False),
        "valor_codigo": pa.Column(str, checks=pa.Check.str_length(min_value=1), nullable=False),
        "etiqueta_categoria": pa.Column(str, nullable=False),
        "universo_aplicacion": pa.Column(str, nullable=False),
        "es_valor_perdido": pa.Column(bool, nullable=False),
    },
    unique=["dataset_id", "tabla", "nombre_variable", "valor_codigo"],
    strict=True,
    coerce=False,
)


VIVIENDAS_STAGING_SCHEMA = pa.DataFrameSchema(
    columns={
        "ubigeo": pa.Column(str, checks=pa.Check.str_matches(r"^\d{6}$"), nullable=False),
        "ccdd": pa.Column(str, checks=pa.Check.str_matches(r"^\d{2}$"), nullable=False),
        "id_vivienda": pa.Column(str, checks=pa.Check.str_length(min_value=1), nullable=False),
    },
    unique=["ubigeo", "id_vivienda"],
    strict=False,
    coerce=False,
)


HOGARES_STAGING_SCHEMA = pa.DataFrameSchema(
    columns={
        "ubigeo": pa.Column(str, checks=pa.Check.str_matches(r"^\d{6}$"), nullable=False),
        "ccdd": pa.Column(str, checks=pa.Check.str_matches(r"^\d{2}$"), nullable=False),
        "id_vivienda": pa.Column(str, checks=pa.Check.str_length(min_value=1), nullable=False),
        "id_hogar": pa.Column(str, checks=pa.Check.str_length(min_value=1), nullable=False),
    },
    unique=["ubigeo", "id_vivienda", "id_hogar"],
    strict=False,
    coerce=False,
)


PERSONAS_STAGING_SCHEMA = pa.DataFrameSchema(
    columns={
        "ubigeo": pa.Column(str, checks=pa.Check.str_matches(r"^\d{6}$"), nullable=False),
        "ccdd": pa.Column(str, checks=pa.Check.str_matches(r"^\d{2}$"), nullable=False),
        "id_vivienda": pa.Column(str, checks=pa.Check.str_length(min_value=1), nullable=False),
        "id_hogar": pa.Column(str, checks=pa.Check.str_length(min_value=1), nullable=False),
        "id_persona": pa.Column(str, checks=pa.Check.str_length(min_value=1), nullable=False),
        "c5p41": pa.Column(
            int,
            checks=pa.Check.between(0, 130),
            nullable=True,
            required=False,
        ),
        "s5_p3": pa.Column(
            int,
            checks=pa.Check.between(0, 130),
            nullable=True,
            required=False,
        ),
    },
    unique=["ubigeo", "id_vivienda", "id_hogar", "id_persona"],
    strict=False,
    coerce=False,
)


CONTROL_DISTRITOS_SCHEMA = pa.DataFrameSchema(
    columns={
        "dataset_id": pa.Column(str, checks=pa.Check.str_length(min_value=1), nullable=False),
        "geo_level": pa.Column(str, checks=pa.Check.isin(["distrito"]), nullable=False),
        "ubigeo_inei": pa.Column(str, checks=pa.Check.str_matches(r"^\d{6}$"), nullable=False),
        "nombre": pa.Column(str, checks=pa.Check.str_length(min_value=1), nullable=False),
        "viviendas_empadronadas": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
        "hogares": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
        "poblacion_censada": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
        "fuente": pa.Column(str, checks=pa.Check.str_length(min_value=1), nullable=False),
    },
    unique=["ubigeo_inei"],
    strict=True,
    coerce=False,
)


DICCIONARIO_GEOGRAFICO_SCHEMA = pa.DataFrameSchema(
    columns={
        "geo_id": pa.Column(
            str,
            checks=pa.Check.str_matches(r"^(pais|dpto|prov|dist):[A-Z0-9]+$"),
            nullable=False,
        ),
        "parent_geo_id": pa.Column(str, nullable=True),
        "geo_level": pa.Column(
            str,
            checks=pa.Check.isin(["pais", "departamento", "provincia", "distrito"]),
            nullable=False,
        ),
        "codigo": pa.Column(str, checks=pa.Check.str_length(min_value=2), nullable=False),
        "ubigeo": pa.Column(str, nullable=True),
        "cod_dpto": pa.Column(str, nullable=True),
        "cod_prov": pa.Column(str, nullable=True),
        "nombre": pa.Column(str, checks=pa.Check.str_length(min_value=1), nullable=False),
        "nombre_busqueda": pa.Column(str, checks=pa.Check.str_length(min_value=1), nullable=False),
        "nombre_dpto": pa.Column(str, nullable=True),
        "nombre_prov": pa.Column(str, nullable=True),
        "nombre_dist": pa.Column(str, nullable=True),
        "area": pa.Column(
            str, checks=pa.Check.isin(["urbano", "rural", "mixto"]), nullable=False
        ),
        "region_natural": pa.Column(
            str,
            checks=pa.Check.isin(["costa", "sierra", "selva", "lima_metropolitana"]),
            nullable=False,
        ),
        "lon": pa.Column(float, checks=pa.Check.between(-82.5, -68.0), nullable=False),
        "lat": pa.Column(float, checks=pa.Check.between(-19.0, 0.5), nullable=False),
        "bbox": pa.Column(pl.List(pl.Float64), nullable=False),
        "area_km2": pa.Column(float, checks=pa.Check.gt(0.0), nullable=False),
        "h3_r6": pa.Column(str, checks=pa.Check.str_length(min_value=10), nullable=False),
        "h3_r7": pa.Column(str, checks=pa.Check.str_length(min_value=10), nullable=False),
        "h3_r8": pa.Column(str, checks=pa.Check.str_length(min_value=10), nullable=False),
        "h3_r9": pa.Column(str, checks=pa.Check.str_length(min_value=10), nullable=False),
    },
    unique=["geo_id"],
    strict=True,
    coerce=False,
)


SURVEY_ESTIMATES_SCHEMA = pa.DataFrameSchema(
    columns={
        "dataset_id": pa.Column(str, checks=pa.Check.str_length(min_value=1), nullable=False),
        "metric_id": pa.Column(str, checks=pa.Check.str_length(min_value=1), nullable=False),
        "geo_level": pa.Column(
            str,
            checks=pa.Check.isin(["pais", "departamento"]),
            nullable=False,
        ),
        "geo_id": pa.Column(
            str,
            checks=pa.Check.str_matches(r"^(pais|dpto):[A-Z0-9]+$"),
            nullable=False,
        ),
        "parent_geo_id": pa.Column(str, nullable=True),
        "nombre": pa.Column(str, nullable=True),
        "estimate": pa.Column(float, nullable=True),
        "display_estimate": pa.Column(float, nullable=True),
        "se": pa.Column(float, nullable=True),
        "ci_low": pa.Column(float, nullable=True),
        "ci_high": pa.Column(float, nullable=True),
        "cv_pct": pa.Column(float, nullable=True),
        "deff": pa.Column(float, nullable=True),
        "df": pa.Column(int, nullable=True),
        "n_unweighted": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
        "n_weighted": pa.Column(float, nullable=True),
        "suppressed": pa.Column(bool, nullable=False),
        "quality_flags": pa.Column(str, nullable=False),
        "source_module": pa.Column(str, checks=pa.Check.str_length(min_value=1), nullable=False),
    },
    unique=["dataset_id", "metric_id", "geo_level", "geo_id"],
    strict=True,
    coerce=False,
)


AGREGADOS_SCHEMA = pa.DataFrameSchema(
    columns={
        "dataset_id": pa.Column(str, checks=pa.Check.str_length(min_value=1), nullable=False),
        "geo_id": pa.Column(
            str,
            checks=pa.Check.str_matches(r"^(pais|dpto|prov|dist):[A-Z0-9]+$"),
            nullable=False,
        ),
        "parent_geo_id": pa.Column(str, nullable=True),
        "geo_level": pa.Column(
            str,
            checks=pa.Check.isin(["pais", "departamento", "provincia", "distrito"]),
            nullable=False,
        ),
        "codigo": pa.Column(str, checks=pa.Check.str_length(min_value=2), nullable=False),
        "nombre": pa.Column(str, checks=pa.Check.str_length(min_value=1), nullable=False),
        "viviendas_empadronadas": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
        "hogares": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
        "pob_censada": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
        "num_viviendas_empadronadas": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
        "den_viviendas_empadronadas": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
        "num_hogares": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
        "den_hogares": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
        "num_pob_censada": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
        "den_pob_censada": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
        "source_mode": pa.Column(
            str,
            checks=pa.Check.isin(["microdata", "official_control"]),
            nullable=False,
        ),
    },
    unique=["geo_id"],
    strict=True,
    coerce=False,
)


SURVEY_ESTIMATES_SCHEMA = pa.DataFrameSchema(
    columns={
        "dataset_id": pa.Column(str, checks=pa.Check.str_length(min_value=1), nullable=False),
        "metric_id": pa.Column(str, checks=pa.Check.str_length(min_value=1), nullable=False),
        "geo_level": pa.Column(
            str,
            checks=pa.Check.isin(["pais", "departamento"]),
            nullable=False,
        ),
        "geo_id": pa.Column(
            str,
            checks=pa.Check.str_matches(r"^(pais|dpto):[A-Z0-9]+$"),
            nullable=False,
        ),
        "parent_geo_id": pa.Column(str, nullable=True),
        "nombre": pa.Column(str, nullable=True),
        "estimate": pa.Column(float, nullable=True),
        "display_estimate": pa.Column(float, nullable=True),
        "se": pa.Column(float, nullable=True),
        "ci_low": pa.Column(float, nullable=True),
        "ci_high": pa.Column(float, nullable=True),
        "cv_pct": pa.Column(float, nullable=True),
        "deff": pa.Column(float, nullable=True),
        "df": pa.Column(int, nullable=True),
        "n_unweighted": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
        "n_weighted": pa.Column(float, nullable=True),
        "suppressed": pa.Column(bool, nullable=False),
        "quality_flags": pa.Column(str, nullable=False),
        "source_module": pa.Column(str, checks=pa.Check.str_length(min_value=1), nullable=False),
    },
    unique=["dataset_id", "metric_id", "geo_level", "geo_id"],
    strict=True,
    coerce=False,
)


_MICRODATA_SCHEMAS: dict[str, pa.DataFrameSchema] = {
    "viviendas": VIVIENDAS_STAGING_SCHEMA,
    "hogares": HOGARES_STAGING_SCHEMA,
    "personas": PERSONAS_STAGING_SCHEMA,
}


def get_microdata_schema(tabla: str) -> pa.DataFrameSchema:
    """Devuelve el esquema Pandera asociado a una tabla de microdatos censales."""
    if tabla not in _MICRODATA_SCHEMAS:
        raise ValueError(f"Tabla de microdatos sin esquema registrado: {tabla!r}.")
    return _MICRODATA_SCHEMAS[tabla]


def assert_code_columns_string(df: pl.DataFrame, code_columns: Sequence[str]) -> None:
    """Verifica que las columnas de código presentes conserven tipo `pl.String` (`RNF-12`)."""
    wrong_types: list[str] = []
    for col in code_columns:
        if col in df.columns and df.schema[col] != pl.String:
            wrong_types.append(f"{col} ({df.schema[col]})")
    if wrong_types:
        raise ContractValidationError(
            "Las columnas de código deben permanecer como texto (String/Utf8): "
            + ", ".join(wrong_types)
        )


def validate_contract(
    df: pl.DataFrame,
    schema: pa.DataFrameSchema,
    *,
    label: str = "tabla",
) -> pl.DataFrame:
    """Valida un DataFrame Polars contra su contrato Pandera con errores descriptivos."""
    try:
        return schema.validate(df, lazy=True)
    except (SchemaError, SchemaErrors) as exc:
        raise ContractValidationError(
            f"Validación de contrato Pandera fallida para {label}: {exc}"
        ) from exc
