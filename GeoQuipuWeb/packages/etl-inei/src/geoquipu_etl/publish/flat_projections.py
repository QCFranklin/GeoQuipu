"""Proyecciones OLAP planas en streaming (`viviendas`, `hogares_flat`, `personas_flat`)."""

from __future__ import annotations

import gc
from pathlib import Path

import polars as pl
import pyarrow as pa
import pyarrow.parquet as pq

DERIVED_VIV_COLS: tuple[str, ...] = (
    "d_area",
    "d_es_vivienda_particular",
    "d_es_vivienda_ocupada_presentes",
)
DERIVED_PER_COLS: tuple[str, ...] = (
    "d_sexo",
    "d_grupo_quinquenal",
    "d_grupo_edad_funcional",
    "d_mayor_15",
    "d_es_alfabeta_15m",
)


def _select_present(df: pl.DataFrame, cols: tuple[str, ...]) -> list[str]:
    return [c for c in cols if c in df.columns]


def _add_attrs_json(df: pl.DataFrame, exclude_cols: set[str]) -> pl.DataFrame:
    extra_cols = [c for c in df.columns if c not in exclude_cols]
    if not extra_cols:
        return df.with_columns(pl.lit("{}").alias("attrs_json"))
    struct_df = df.select(pl.struct(extra_cols).alias("_raw_struct"))
    return df.with_columns(struct_df["_raw_struct"].struct.json_encode().alias("attrs_json"))


class _StreamingParquetWriter:
    """Escritor Parquet incremental en Arrow que mantiene esquema nullable estable."""

    def __init__(self, out_path: Path) -> None:
        self.out_path = out_path
        self._writer: pq.ParquetWriter | None = None
        self._schema: pa.Schema | None = None
        self.rows = 0

    def write_df(self, df: pl.DataFrame) -> None:
        if df.height == 0:
            return
        tbl = df.to_arrow()
        if self._schema is None:
            self._schema = pa.schema(
                [pa.field(f.name, f.type, nullable=True) for f in tbl.schema]
            )
            self._writer = pq.ParquetWriter(
                self.out_path,
                self._schema,
                compression="zstd",
                compression_level=6,
            )
        elif tbl.schema != self._schema:
            tbl = tbl.cast(self._schema)
        assert self._writer is not None
        self._writer.write_table(tbl)
        self.rows += df.height

    def close(self, empty_fallback: pl.DataFrame | None = None) -> None:
        if self._writer is not None:
            self._writer.close()
            self._writer = None
        elif empty_fallback is not None:
            empty_fallback.write_parquet(self.out_path, compression="zstd", compression_level=6)


def _files_by_ccdd(base_dir: Path, ccdd_filter: str | None) -> dict[str, list[Path]]:
    pattern = f"ccdd={ccdd_filter}/*.parquet" if ccdd_filter else "ccdd=*/*.parquet"
    grouped: dict[str, list[Path]] = {}
    for path in sorted(base_dir.glob(pattern)):
        part_name = path.parent.name
        if not part_name.startswith("ccdd="):
            continue
        code = part_name.split("=", 1)[1]
        grouped.setdefault(code, []).append(path)
    return grouped


def _write_chunked_attrs_json(
    writer: _StreamingParquetWriter,
    df_raw: pl.DataFrame,
    core_cols: list[str],
    *,
    chunk_size: int = 200_000,
) -> pl.DataFrame:
    core_set = set(core_cols)
    out_cols = [*core_cols, "attrs_json"]
    if df_raw.height == 0:
        return _add_attrs_json(df_raw, core_set).select(out_cols)
    empty_sample = _add_attrs_json(df_raw.head(0), core_set).select(out_cols)
    for offset in range(0, df_raw.height, chunk_size):
        chunk = _add_attrs_json(df_raw.slice(offset, chunk_size), core_set).select(out_cols)
        writer.write_df(chunk)
        del chunk
    return empty_sample


def build_flat_projections(
    micro_dir: Path,
    olap_dir: Path,
    *,
    dataset_id: str,
    ccdd_filter: str | None = None,
) -> dict[str, Path]:
    """Materializa en streaming `viviendas`, `hogares_flat` y `personas_flat` por `ccdd`."""
    viv_by_ccdd = _files_by_ccdd(micro_dir / "viviendas", ccdd_filter)
    hog_by_ccdd = _files_by_ccdd(micro_dir / "hogares", ccdd_filter)
    per_by_ccdd = _files_by_ccdd(micro_dir / "personas", ccdd_filter)

    if not (viv_by_ccdd and hog_by_ccdd and per_by_ccdd):
        return {}

    all_ccdds = sorted(set(viv_by_ccdd) & set(hog_by_ccdd) & set(per_by_ccdd))
    if not all_ccdds:
        return {}

    olap_dir.mkdir(parents=True, exist_ok=True)
    viv_path = olap_dir / "viviendas.parquet"
    hog_path = olap_dir / "hogares_flat.parquet"
    per_path = olap_dir / "personas_flat.parquet"

    viv_writer = _StreamingParquetWriter(viv_path)
    hog_writer = _StreamingParquetWriter(hog_path)
    per_writer = _StreamingParquetWriter(per_path)
    viv_empty: pl.DataFrame | None = None
    hog_empty: pl.DataFrame | None = None
    per_empty: pl.DataFrame | None = None

    try:
        for code in all_ccdds:
            viv = pl.concat([pl.read_parquet(p) for p in viv_by_ccdd[code]]).sort(
                ["ubigeo", "id_vivienda"]
            )
            hog = pl.concat([pl.read_parquet(p) for p in hog_by_ccdd[code]]).sort(
                ["ubigeo", "id_vivienda", "id_hogar"]
            )
            per = pl.concat([pl.read_parquet(p) for p in per_by_ccdd[code]]).sort(
                ["ubigeo", "id_vivienda", "id_hogar", "id_persona"]
            )

            viv_personas = (
                per.group_by(["ubigeo", "id_vivienda"])
                .len()
                .rename({"len": "n_personas"})
                .with_columns(pl.col("n_personas").cast(pl.Int32))
            )
            viv_with_ds = viv.join(
                viv_personas, on=["ubigeo", "id_vivienda"], how="left", maintain_order="left"
            ).with_columns(
                pl.lit(dataset_id).alias("dataset_id"),
                pl.col("ubigeo").str.slice(0, 2).alias("cod_dpto"),
                pl.col("ubigeo").str.slice(0, 4).alias("cod_prov"),
                (pl.lit("dist:") + pl.col("ubigeo")).alias("geo_id"),
                pl.col("n_personas").fill_null(0).cast(pl.Int32),
                *([] if "d_area" in viv.columns else [pl.lit("desconocido").alias("d_area")]),
                *(
                    []
                    if "d_es_vivienda_particular" in viv.columns
                    else [pl.lit(False).alias("d_es_vivienda_particular")]
                ),
                *(
                    []
                    if "d_es_vivienda_ocupada_presentes" in viv.columns
                    else [pl.lit(False).alias("d_es_vivienda_ocupada_presentes")]
                ),
            )
            viv_core_cols = [
                "dataset_id",
                "ubigeo",
                "ccdd",
                "cod_dpto",
                "cod_prov",
                "geo_id",
                "id_vivienda",
                *DERIVED_VIV_COLS,
                "n_personas",
            ]
            viv_sample = _write_chunked_attrs_json(viv_writer, viv_with_ds, viv_core_cols)
            if viv_empty is None:
                viv_empty = viv_sample

            inherited_viv_attrs = [
                c for c in ("c2p13",) if c in viv.columns and c not in hog.columns
            ]
            viv_join_cols = [
                "ubigeo",
                "id_vivienda",
                *DERIVED_VIV_COLS,
                *inherited_viv_attrs,
            ]
            viv_join_df = viv_with_ds.select(viv_join_cols)
            del viv, viv_personas, viv_with_ds

            age_col = (
                "c5p41" if "c5p41" in per.columns else ("s5_p3" if "s5_p3" in per.columns else None)
            )
            att_col = (
                "c5p14"
                if "c5p14" in per.columns
                else ("s5_p11" if "s5_p11" in per.columns else None)
            )
            if age_col and att_col:
                hog_nbi4 = (
                    per.select(["ubigeo", "id_vivienda", "id_hogar", age_col, att_col])
                    .with_columns(
                        pl.col(age_col).cast(pl.Int64, strict=False).alias("_age"),
                        pl.col(att_col).cast(pl.Int64, strict=False).alias("_att"),
                    )
                    .group_by(["ubigeo", "id_vivienda", "id_hogar"])
                    .agg(
                        (pl.col("_age").is_between(6, 12) & (pl.col("_att") == 2))
                        .sum()
                        .cast(pl.Int32)
                        .alias("n_ninos_6_12_no_asisten")
                    )
                )
                hog_joined = hog.join(
                    viv_join_df, on=["ubigeo", "id_vivienda"], how="left", maintain_order="left"
                ).join(
                    hog_nbi4,
                    on=["ubigeo", "id_vivienda", "id_hogar"],
                    how="left",
                    maintain_order="left",
                )
                del hog_nbi4
            else:
                hog_joined = hog.join(
                    viv_join_df, on=["ubigeo", "id_vivienda"], how="left", maintain_order="left"
                ).with_columns(pl.lit(0, dtype=pl.Int32).alias("n_ninos_6_12_no_asisten"))
            del hog, viv_join_df

            hog_flat_raw = hog_joined.with_columns(
                pl.lit(dataset_id).alias("dataset_id"),
                pl.col("ubigeo").str.slice(0, 2).alias("cod_dpto"),
                pl.col("ubigeo").str.slice(0, 4).alias("cod_prov"),
                (pl.lit("dist:") + pl.col("ubigeo")).alias("geo_id"),
                pl.col("n_ninos_6_12_no_asisten").fill_null(0).cast(pl.Int32),
            )
            del hog_joined

            hog_core_cols = [
                "dataset_id",
                "ubigeo",
                "ccdd",
                "cod_dpto",
                "cod_prov",
                "geo_id",
                "id_vivienda",
                "id_hogar",
                *_select_present(hog_flat_raw, (*DERIVED_VIV_COLS, "n_ninos_6_12_no_asisten")),
            ]
            hog_sample = _write_chunked_attrs_json(hog_writer, hog_flat_raw, hog_core_cols)
            if hog_empty is None:
                hog_empty = hog_sample

            hog_join_df = hog_flat_raw.select(
                [
                    "ubigeo",
                    "id_vivienda",
                    "id_hogar",
                    *_select_present(hog_flat_raw, DERIVED_VIV_COLS),
                ]
            )
            del hog_flat_raw

            per_core_cols = [
                "dataset_id",
                "ubigeo",
                "ccdd",
                "cod_dpto",
                "cod_prov",
                "geo_id",
                "id_vivienda",
                "id_hogar",
                "id_persona",
                *_select_present(hog_join_df, DERIVED_VIV_COLS),
                *_select_present(per, DERIVED_PER_COLS),
            ]
            if per.height == 0:
                empty_per_slice = (
                    per.join(
                        hog_join_df,
                        on=["ubigeo", "id_vivienda", "id_hogar"],
                        how="left",
                    )
                    .with_columns(
                        pl.lit(dataset_id).alias("dataset_id"),
                        pl.col("ubigeo").str.slice(0, 2).alias("cod_dpto"),
                        pl.col("ubigeo").str.slice(0, 4).alias("cod_prov"),
                        (pl.lit("dist:") + pl.col("ubigeo")).alias("geo_id"),
                    )
                )
                sample_per = _add_attrs_json(empty_per_slice, set(per_core_cols)).select(
                    [*per_core_cols, "attrs_json"]
                )
                if per_empty is None:
                    per_empty = sample_per
            else:
                per_chunk_size = 200_000
                for offset in range(0, per.height, per_chunk_size):
                    per_slice = per.slice(offset, per_chunk_size)
                    per_flat_chunk = per_slice.join(
                        hog_join_df,
                        on=["ubigeo", "id_vivienda", "id_hogar"],
                        how="left",
                        maintain_order="left",
                    ).with_columns(
                        pl.lit(dataset_id).alias("dataset_id"),
                        pl.col("ubigeo").str.slice(0, 2).alias("cod_dpto"),
                        pl.col("ubigeo").str.slice(0, 4).alias("cod_prov"),
                        (pl.lit("dist:") + pl.col("ubigeo")).alias("geo_id"),
                    )
                    per_out_chunk = _add_attrs_json(per_flat_chunk, set(per_core_cols)).select(
                        [*per_core_cols, "attrs_json"]
                    )
                    if per_empty is None:
                        per_empty = per_out_chunk.head(0)
                    per_writer.write_df(per_out_chunk)
                    del per_slice, per_flat_chunk, per_out_chunk

            del per, hog_join_df
            gc.collect()
    finally:
        viv_writer.close(viv_empty)
        hog_writer.close(hog_empty)
        per_writer.close(per_empty)

    return {
        "viviendas": viv_path,
        "hogares_flat": hog_path,
        "personas_flat": per_path,
    }
