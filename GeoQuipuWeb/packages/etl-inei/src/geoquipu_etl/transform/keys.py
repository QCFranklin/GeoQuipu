"""Claves compuestas, jerarquías `geo_id` e integridad referencial (`SPEC-01 §3.1`)."""

from __future__ import annotations

from collections.abc import Mapping

import polars as pl

from geoquipu_etl.contracts import ContractValidationError, assert_code_columns_string

KEY_COLUMNS_BY_TABLE: dict[str, tuple[str, ...]] = {
    "viviendas": ("ubigeo", "id_vivienda"),
    "hogares": ("ubigeo", "id_vivienda", "id_hogar"),
    "personas": ("ubigeo", "id_vivienda", "id_hogar", "id_persona"),
}


def attach_territorial_geo_ids(df: pl.DataFrame) -> pl.DataFrame:
    """Agrega `geo_id` (`dist:<ubigeo>`), `cod_dpto` y `cod_prov` preservando tipo textual."""
    assert_code_columns_string(df, ["ubigeo", "ccdd"])
    if "ubigeo" not in df.columns:
        raise ContractValidationError("Falta columna obligatoria 'ubigeo' para derivar geo_id.")

    return df.with_columns(
        pl.col("ubigeo").str.slice(0, 2).alias("cod_dpto"),
        pl.col("ubigeo").str.slice(0, 4).alias("cod_prov"),
        (pl.lit("dist:") + pl.col("ubigeo")).alias("geo_id"),
    )


def _assert_unique_keys(df: pl.DataFrame, tabla: str) -> None:
    key_cols = list(KEY_COLUMNS_BY_TABLE[tabla])
    missing = [col for col in key_cols if col not in df.columns]
    if missing:
        raise ContractValidationError(
            f"Faltan columnas clave {missing} en tabla '{tabla}'."
        )
    assert_code_columns_string(df, key_cols)

    null_counts = df.select([pl.col(c).is_null().sum().alias(c) for c in key_cols]).to_dicts()[0]
    cols_with_nulls = {c: n for c, n in null_counts.items() if n > 0}
    if cols_with_nulls:
        raise ContractValidationError(
            f"Claves con valores nulos en '{tabla}': {cols_with_nulls}."
        )

    dups = df.group_by(key_cols).len().filter(pl.col("len") > 1).height
    if dups > 0:
        raise ContractValidationError(
            f"Se detectaron {dups} claves compuestas duplicadas en '{tabla}' ({key_cols})."
        )


def validate_referential_integrity(tables: Mapping[str, pl.DataFrame]) -> None:
    """Verifica integridad 100% entre niveles jerárquicos: personas -> hogares -> viviendas."""
    viv = tables.get("viviendas")
    hog = tables.get("hogares")
    per = tables.get("personas")

    if viv is not None and hog is not None:
        orphan_hog = hog.join(
            viv.select(["ubigeo", "id_vivienda"]).unique(),
            on=["ubigeo", "id_vivienda"],
            how="anti",
        )
        if orphan_hog.height > 0:
            raise ContractValidationError(
                f"Integridad referencial rota: {orphan_hog.height} hogares sin vivienda padre."
            )

    if hog is not None and per is not None:
        orphan_per = per.join(
            hog.select(["ubigeo", "id_vivienda", "id_hogar"]).unique(),
            on=["ubigeo", "id_vivienda", "id_hogar"],
            how="anti",
        )
        if orphan_per.height > 0:
            raise ContractValidationError(
                f"Integridad referencial rota: {orphan_per.height} personas sin hogar padre."
            )


def ensure_composite_keys_and_geo_ids(
    tables: Mapping[str, pl.DataFrame],
) -> dict[str, pl.DataFrame]:
    """Valida claves únicas, agrega `geo_id` territorial y verifica integridad referencial."""
    normalized: dict[str, pl.DataFrame] = {}
    for tabla in ("viviendas", "hogares", "personas"):
        df = tables.get(tabla)
        if df is None:
            continue
        _assert_unique_keys(df, tabla)
        normalized[tabla] = attach_territorial_geo_ids(df)

    validate_referential_integrity(normalized)
    return normalized
