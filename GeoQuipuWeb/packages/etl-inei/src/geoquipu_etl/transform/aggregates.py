"""Materialización de agregados básicos por nivel geográfico (`IMPL-01 §2.6`)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import polars as pl
from pydantic import BaseModel, Field

from geoquipu_etl.contracts import AGREGADOS_SCHEMA, validate_contract
from geoquipu_etl.sources import load_control_distritos, load_control_totales
from geoquipu_etl.transform.metric_aggregates import (
    build_metric_aggregates,
    build_metric_aggregates_from_cuadros,
)

AGG_LEVELS: tuple[str, ...] = ("pais", "departamento", "provincia", "distrito")


class AggBuildResult(BaseModel):
    """Resultado verificable de `build-agg` provisional MVP."""

    dataset_id: str
    source_mode: Literal["microdata", "official_control"]
    ccdd_filter: str | None = None
    counts_by_level: dict[str, int] = Field(default_factory=dict)
    total_pob_censada: int
    total_viviendas_empadronadas: int
    total_hogares: int
    agg_paths: dict[str, Path] = Field(default_factory=dict)
    web_paths: dict[str, Path] = Field(default_factory=dict)


def _read_microdata_counts(micro_dir: Path, *, ccdd_filter: str | None) -> pl.DataFrame | None:
    part_pattern = f"ccdd={ccdd_filter}/*.parquet" if ccdd_filter else "ccdd=*/*.parquet"
    viv_files = sorted((micro_dir / "viviendas").glob(part_pattern))
    hog_files = sorted((micro_dir / "hogares").glob(part_pattern))
    per_files = sorted((micro_dir / "personas").glob(part_pattern))

    if not (viv_files and hog_files and per_files):
        return None

    viv = (
        pl.concat([pl.read_parquet(p, columns=["ubigeo"]) for p in viv_files])
        .group_by("ubigeo")
        .agg(pl.len().cast(pl.Int64).alias("viviendas_empadronadas"))
    )
    hog = (
        pl.concat([pl.read_parquet(p, columns=["ubigeo"]) for p in hog_files])
        .group_by("ubigeo")
        .agg(pl.len().cast(pl.Int64).alias("hogares"))
    )
    per = (
        pl.concat([pl.read_parquet(p, columns=["ubigeo"]) for p in per_files])
        .group_by("ubigeo")
        .agg(pl.len().cast(pl.Int64).alias("pob_censada"))
    )

    return (
        viv.join(hog, on="ubigeo", how="full", coalesce=True)
        .join(per, on="ubigeo", how="full", coalesce=True)
        .with_columns(
            pl.col("viviendas_empadronadas").fill_null(0),
            pl.col("hogares").fill_null(0),
            pl.col("pob_censada").fill_null(0),
        )
        .sort("ubigeo")
    )


def _enrich_with_geo_names(
    dist_counts: pl.DataFrame,
    geo_dict: pl.DataFrame | None,
) -> pl.DataFrame:
    if geo_dict is None:
        return dist_counts

    dist_meta = geo_dict.filter(pl.col("geo_level") == "distrito").select(
        pl.col("ubigeo"),
        pl.col("nombre").alias("geo_nombre"),
    )
    return dist_counts.join(dist_meta, on="ubigeo", how="left").with_columns(
        pl.coalesce([pl.col("geo_nombre"), pl.col("nombre")]).alias("nombre")
    ).drop("geo_nombre")


def _format_agg_df(df: pl.DataFrame, *, dataset_id: str, source_mode: str) -> pl.DataFrame:
    formatted = df.with_columns(
        pl.lit(dataset_id).alias("dataset_id"),
        pl.col("viviendas_empadronadas").cast(pl.Int64).alias("num_viviendas_empadronadas"),
        pl.col("viviendas_empadronadas").cast(pl.Int64).alias("den_viviendas_empadronadas"),
        pl.col("hogares").cast(pl.Int64).alias("num_hogares"),
        pl.col("hogares").cast(pl.Int64).alias("den_hogares"),
        pl.col("pob_censada").cast(pl.Int64).alias("num_pob_censada"),
        pl.col("pob_censada").cast(pl.Int64).alias("den_pob_censada"),
        pl.lit(source_mode).alias("source_mode"),
    ).select(
        [
            "dataset_id",
            "geo_id",
            "parent_geo_id",
            "geo_level",
            "codigo",
            "nombre",
            "viviendas_empadronadas",
            "hogares",
            "pob_censada",
            "num_viviendas_empadronadas",
            "den_viviendas_empadronadas",
            "num_hogares",
            "den_hogares",
            "num_pob_censada",
            "den_pob_censada",
            "source_mode",
        ]
    )
    return validate_contract(formatted, AGREGADOS_SCHEMA, label=f"agregados ({dataset_id})")


def build_aggregates(
    dataset_id: str,
    *,
    staging_dir: Path,
    ccdd_filter: str | None = None,
    control_distritos: pl.DataFrame | None = None,
    control_totales: pl.DataFrame | None = None,
) -> AggBuildResult:
    """Construye `agg/agregados_<geo_level>.parquet` y copia ligera para web."""
    geo_dict_path = staging_dir / "geo" / "diccionario_geografico.parquet"
    geo_dict = pl.read_parquet(geo_dict_path) if geo_dict_path.is_file() else None

    micro_counts = _read_microdata_counts(staging_dir / "micro", ccdd_filter=ccdd_filter)
    ctrl_dist = (
        control_distritos
        if control_distritos is not None
        else load_control_distritos(dataset_id, ccdd_filter=ccdd_filter)
    )
    if ccdd_filter is not None:
        ctrl_dist = ctrl_dist.filter(pl.col("ubigeo_inei").str.starts_with(ccdd_filter))

    if micro_counts is not None:
        source_mode: Literal["microdata", "official_control"] = "microdata"
        dist_base = micro_counts.join(
            ctrl_dist.select([pl.col("ubigeo_inei").alias("ubigeo"), "nombre"]),
            on="ubigeo",
            how="left",
        ).with_columns(pl.coalesce([pl.col("nombre"), pl.col("ubigeo")]).alias("nombre"))
    else:
        source_mode = "official_control"
        dist_base = ctrl_dist.select(
            pl.col("ubigeo_inei").alias("ubigeo"),
            pl.col("nombre"),
            pl.col("viviendas_empadronadas").cast(pl.Int64),
            pl.col("hogares").cast(pl.Int64),
            pl.col("poblacion_censada").cast(pl.Int64).alias("pob_censada"),
        )

    dist_base = _enrich_with_geo_names(dist_base, geo_dict)
    dist_rows = dist_base.with_columns(
        (pl.lit("dist:") + pl.col("ubigeo")).alias("geo_id"),
        (pl.lit("prov:") + pl.col("ubigeo").str.slice(0, 4)).alias("parent_geo_id"),
        pl.lit("distrito").alias("geo_level"),
        pl.col("ubigeo").alias("codigo"),
    )

    prov_lookup = (
        geo_dict.filter(pl.col("geo_level") == "provincia").select(
            [pl.col("codigo"), pl.col("nombre").alias("geo_nombre")]
        )
        if geo_dict is not None
        else pl.DataFrame(schema={"codigo": pl.String, "geo_nombre": pl.String})
    )
    prov_rows = (
        dist_base.with_columns(
            pl.col("ubigeo").str.slice(0, 4).alias("codigo"),
            pl.col("ubigeo").str.slice(0, 2).alias("cod_dpto"),
        )
        .group_by(["codigo", "cod_dpto"])
        .agg(
            pl.col("viviendas_empadronadas").sum(),
            pl.col("hogares").sum(),
            pl.col("pob_censada").sum(),
        )
        .join(prov_lookup, on="codigo", how="left")
        .with_columns(
            (pl.lit("prov:") + pl.col("codigo")).alias("geo_id"),
            (pl.lit("dpto:") + pl.col("cod_dpto")).alias("parent_geo_id"),
            pl.lit("provincia").alias("geo_level"),
            pl.coalesce([pl.col("geo_nombre"), pl.col("codigo")]).alias("nombre"),
        )
    )

    if control_totales is not None:
        dpto_names_ctrl = control_totales
    else:
        try:
            dpto_names_ctrl = load_control_totales(dataset_id)
        except FileNotFoundError:
            dpto_names_ctrl = pl.DataFrame(
                schema={"geo_level": pl.String, "codigo": pl.String, "nombre": pl.String}
            )
    dpto_ctrl_lookup = dpto_names_ctrl.filter(pl.col("geo_level") == "departamento").select(
        [pl.col("codigo"), pl.col("nombre").alias("ctrl_nombre")]
    )
    dpto_geo_lookup = (
        geo_dict.filter(pl.col("geo_level") == "departamento").select(
            [pl.col("codigo"), pl.col("nombre").alias("geo_nombre")]
        )
        if geo_dict is not None
        else pl.DataFrame(schema={"codigo": pl.String, "geo_nombre": pl.String})
    )

    dpto_rows = (
        dist_base.with_columns(pl.col("ubigeo").str.slice(0, 2).alias("codigo"))
        .group_by("codigo")
        .agg(
            pl.col("viviendas_empadronadas").sum(),
            pl.col("hogares").sum(),
            pl.col("pob_censada").sum(),
        )
        .join(dpto_geo_lookup, on="codigo", how="left")
        .join(dpto_ctrl_lookup, on="codigo", how="left")
        .with_columns(
            (pl.lit("dpto:") + pl.col("codigo")).alias("geo_id"),
            pl.lit("pais:PER").alias("parent_geo_id"),
            pl.lit("departamento").alias("geo_level"),
            pl.coalesce([pl.col("geo_nombre"), pl.col("ctrl_nombre"), pl.col("codigo")]).alias(
                "nombre"
            ),
        )
    )

    pais_rows = (
        dpto_rows.select(
            pl.lit("pais:PER").alias("geo_id"),
            pl.lit(None, dtype=pl.String).alias("parent_geo_id"),
            pl.lit("pais").alias("geo_level"),
            pl.lit("PER").alias("codigo"),
            pl.lit("Perú").alias("nombre"),
            pl.col("viviendas_empadronadas").sum(),
            pl.col("hogares").sum(),
            pl.col("pob_censada").sum(),
        )
    )

    frames = {
        "pais": _format_agg_df(pais_rows, dataset_id=dataset_id, source_mode=source_mode),
        "departamento": _format_agg_df(
            dpto_rows, dataset_id=dataset_id, source_mode=source_mode
        ).sort("geo_id"),
        "provincia": _format_agg_df(
            prov_rows, dataset_id=dataset_id, source_mode=source_mode
        ).sort("geo_id"),
        "distrito": _format_agg_df(
            dist_rows, dataset_id=dataset_id, source_mode=source_mode
        ).sort("geo_id"),
    }

    agg_dir = staging_dir / "agg"
    web_dir = staging_dir / "web"
    agg_dir.mkdir(parents=True, exist_ok=True)
    web_dir.mkdir(parents=True, exist_ok=True)

    agg_paths: dict[str, Path] = {}
    web_paths: dict[str, Path] = {}
    counts_by_level: dict[str, int] = {}

    for lvl, df_lvl in frames.items():
        agg_file = agg_dir / f"agregados_{lvl}.parquet"
        web_file = web_dir / f"{dataset_id}_agregados_{lvl}.parquet"
        df_lvl.write_parquet(agg_file, compression="zstd", compression_level=6)
        df_lvl.write_parquet(web_file, compression="zstd", compression_level=6)
        agg_paths[lvl] = agg_file
        web_paths[lvl] = web_file
        counts_by_level[lvl] = df_lvl.height

    if (staging_dir / "olap" / "viviendas.parquet").is_file():
        build_metric_aggregates(
            dataset_id,
            olap_dir=staging_dir / "olap",
            agg_dir=agg_dir,
            source_mode=source_mode,
        )

    pais_row = frames["pais"].to_dicts()[0]
    return AggBuildResult(
        dataset_id=dataset_id,
        source_mode=source_mode,
        ccdd_filter=ccdd_filter,
        counts_by_level=counts_by_level,
        total_pob_censada=int(pais_row["pob_censada"]),
        total_viviendas_empadronadas=int(pais_row["viviendas_empadronadas"]),
        total_hogares=int(pais_row["hogares"]),
        agg_paths=agg_paths,
        web_paths=web_paths,
    )


__all__ = [
    "AGG_LEVELS",
    "AggBuildResult",
    "build_aggregates",
    "build_metric_aggregates",
    "build_metric_aggregates_from_cuadros",
]
