"""Carga idempotente en ClickHouse (`MergeTree ZSTD` + Dictionaries `COMPLEX_KEY_HASHED`)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import clickhouse_connect
import polars as pl
from pydantic import BaseModel, Field

from geoquipu_core import get_settings
from geoquipu_etl.publish.clickhouse_schema import ensure_database_and_schema


class ClickHouseLoadResult(BaseModel):
    """Resumen verificable de carga OLAP para un `dataset_id`."""

    database: str
    dataset_id: str
    loaded_tables: dict[str, int] = Field(default_factory=dict)
    reloaded_dictionaries: list[str] = Field(default_factory=list)


class HarmonizationLoadResult(BaseModel):
    """Resumen verificable de carga OLAP de un crosswalk intercensal (`SPEC-02 §2`)."""

    database: str
    crosswalk_id: str
    rows_loaded: int


def _resolve_etl_credentials(
    *,
    host: str | None = None,
    port: int | None = None,
    user: str | None = None,
    password: str | None = None,
) -> tuple[str, int, str, str]:
    settings = get_settings()
    resolved_host = host or settings.clickhouse_host
    resolved_port = port or settings.clickhouse_port

    if user is not None:
        resolved_user = user
    else:
        env_etl_user = os.environ.get("CLICKHOUSE_ETL_USER", "").strip()
        if env_etl_user:
            resolved_user = env_etl_user
        elif settings.clickhouse_user in {"", "geoquipu_ro"}:
            resolved_user = "geoquipu_etl"
        else:
            resolved_user = settings.clickhouse_user

    if password is not None:
        resolved_pwd = password
    else:
        env_etl_pwd = os.environ.get("CLICKHOUSE_ETL_PASSWORD", "").strip()
        if env_etl_pwd:
            resolved_pwd = env_etl_pwd
        elif resolved_user == "geoquipu_etl" and settings.clickhouse_user == "geoquipu_ro":
            resolved_pwd = "change_me_etl"
        else:
            resolved_pwd = settings.clickhouse_password or "change_me_etl"

    return resolved_host, resolved_port, resolved_user, resolved_pwd


def _replace_dataset_partition(
    client: Any,
    *,
    db: str,
    table: str,
    dataset_id: str,
    df: pl.DataFrame,
) -> int:
    safe_ds = dataset_id.replace("'", "\\'")
    client.command(f"ALTER TABLE {db}.{table} DROP PARTITION '{safe_ds}'")
    if df.height == 0:
        return 0
    client.insert_arrow(f"{db}.{table}", df.to_arrow())
    return df.height


def _replace_dataset_partition_parquet(
    client: Any,
    *,
    db: str,
    table: str,
    dataset_id: str,
    parquet_path: Path,
    batch_size: int = 200_000,
) -> int:
    import pyarrow as pa
    import pyarrow.parquet as pq

    safe_ds = dataset_id.replace("'", "\\'")
    client.command(f"ALTER TABLE {db}.{table} DROP PARTITION '{safe_ds}'")
    pq_file = pq.ParquetFile(parquet_path)
    if pq_file.metadata.num_rows == 0:
        return 0
    total_rows = 0
    for batch in pq_file.iter_batches(batch_size=batch_size):
        if batch.num_rows == 0:
            continue
        client.insert_arrow(f"{db}.{table}", pa.Table.from_batches([batch]))
        total_rows += batch.num_rows
    return total_rows


def load_release_to_clickhouse(
    dataset_id: str,
    *,
    release_dir: Path,
    database: str | None = None,
    host: str | None = None,
    port: int | None = None,
    user: str | None = None,
    password: str | None = None,
) -> ClickHouseLoadResult:
    """Carga un `dataset_id` de `data/release/<id>/` hacia ClickHouse idempotente."""
    settings = get_settings()
    db = database or settings.clickhouse_database
    ch_host, ch_port, ch_user, ch_pwd = _resolve_etl_credentials(
        host=host, port=port, user=user, password=password
    )

    client = clickhouse_connect.get_client(
        host=ch_host,
        port=ch_port,
        username=ch_user,
        password=ch_pwd,
    )
    ensure_database_and_schema(client, db=db, dict_user=ch_user, dict_password=ch_pwd)

    ds_dir = release_dir / dataset_id
    loaded: dict[str, int] = {}

    geo_dict_path = ds_dir / "dict" / "diccionario_geografico.parquet"
    if geo_dict_path.is_file():
        geo_df = (
            pl.read_parquet(geo_dict_path)
            .drop("bbox")
            .with_columns(pl.lit(dataset_id).alias("dataset_id"))
            .select(
                [
                    "dataset_id",
                    "geo_id",
                    "parent_geo_id",
                    "geo_level",
                    "codigo",
                    "ubigeo",
                    "cod_dpto",
                    "cod_prov",
                    "nombre",
                    "nombre_busqueda",
                    "nombre_dpto",
                    "nombre_prov",
                    "nombre_dist",
                    "area",
                    "region_natural",
                    "lon",
                    "lat",
                    "area_km2",
                    "h3_r6",
                    "h3_r7",
                    "h3_r8",
                    "h3_r9",
                ]
            )
        )
        loaded["unidades_geograficas_meta"] = _replace_dataset_partition(
            client,
            db=db,
            table="unidades_geograficas_meta",
            dataset_id=dataset_id,
            df=geo_df,
        )

    cod_path = ds_dir / "dict" / "codigos_variables.parquet"
    if cod_path.is_file():
        cod_df = pl.read_parquet(cod_path)
        loaded["codigos_variables"] = _replace_dataset_partition(
            client,
            db=db,
            table="codigos_variables",
            dataset_id=dataset_id,
            df=cod_df,
        )

    agg_dir = ds_dir / "agg"
    agg_files = sorted(agg_dir.glob("agregados_*.parquet")) if agg_dir.is_dir() else []
    if agg_files:
        agg_df = pl.concat([pl.read_parquet(p) for p in agg_files])
        loaded["agregados_territoriales"] = _replace_dataset_partition(
            client,
            db=db,
            table="agregados_territoriales",
            dataset_id=dataset_id,
            df=agg_df,
        )

    metric_agg_path = agg_dir / "metric_agregados.parquet"
    if metric_agg_path.is_file():
        m_agg_df = pl.read_parquet(metric_agg_path)
        loaded["metric_agregados"] = _replace_dataset_partition(
            client,
            db=db,
            table="metric_agregados",
            dataset_id=dataset_id,
            df=m_agg_df,
        )

    survey_est_path = agg_dir / "survey_estimates.parquet"
    if survey_est_path.is_file():
        s_est_df = pl.read_parquet(survey_est_path)
        loaded["survey_estimates"] = _replace_dataset_partition(
            client,
            db=db,
            table="survey_estimates",
            dataset_id=dataset_id,
            df=s_est_df,
        )

    for olap_table in ("viviendas", "hogares_flat", "personas_flat"):
        olap_file = ds_dir / "olap" / f"{olap_table}.parquet"
        if olap_file.is_file():
            loaded[olap_table] = _replace_dataset_partition_parquet(
                client,
                db=db,
                table=olap_table,
                dataset_id=dataset_id,
                parquet_path=olap_file,
            )

    client.command(f"SYSTEM RELOAD DICTIONARY {db}.dict_territorios")
    client.command(f"SYSTEM RELOAD DICTIONARY {db}.dict_codigos_variables")

    return ClickHouseLoadResult(
        database=db,
        dataset_id=dataset_id,
        loaded_tables=loaded,
        reloaded_dictionaries=[f"{db}.dict_territorios", f"{db}.dict_codigos_variables"],
    )


def load_harmonization_to_clickhouse(
    crosswalk_id: str,
    *,
    crosswalk_parquet: Path,
    database: str | None = None,
    host: str | None = None,
    port: int | None = None,
    user: str | None = None,
    password: str | None = None,
) -> HarmonizationLoadResult:
    """Carga idempotentemente `ubigeo_crosswalk.parquet` en `{db}.ubigeo_crosswalk`."""
    if not crosswalk_parquet.is_file():
        raise FileNotFoundError(
            f"No existe ubigeo_crosswalk.parquet para cargar en OLAP: {crosswalk_parquet}"
        )

    settings = get_settings()
    db = database or settings.clickhouse_database
    resolved_host, resolved_port, resolved_user, resolved_pwd = _resolve_etl_credentials(
        host=host, port=port, user=user, password=password
    )
    dict_ro_user = (
        settings.clickhouse_user
        if settings.clickhouse_user not in {"", "geoquipu_etl"}
        else resolved_user
    )
    dict_ro_pwd = (
        settings.clickhouse_password
        if dict_ro_user == settings.clickhouse_user
        else resolved_pwd
    )

    client = clickhouse_connect.get_client(
        host=resolved_host,
        port=resolved_port,
        username=resolved_user,
        password=resolved_pwd,
    )
    ensure_database_and_schema(
        client,
        db=db,
        dict_user=dict_ro_user,
        dict_password=dict_ro_pwd,
    )

    df = pl.read_parquet(crosswalk_parquet).filter(pl.col("crosswalk_id") == crosswalk_id)
    safe_cw = crosswalk_id.replace("'", "\\'")
    client.command(f"ALTER TABLE {db}.ubigeo_crosswalk DROP PARTITION '{safe_cw}'")
    if df.height > 0:
        client.insert_arrow(f"{db}.ubigeo_crosswalk", df.to_arrow())

    return HarmonizationLoadResult(
        database=db,
        crosswalk_id=crosswalk_id,
        rows_loaded=df.height,
    )
