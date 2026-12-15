"""Cuadratura de microdatos contra cifras control INEI y escritura Parquet particionada."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Literal

import polars as pl
from pydantic import BaseModel, Field

from geoquipu_etl.contracts import ContractValidationError
from geoquipu_etl.transform.keys import KEY_COLUMNS_BY_TABLE


class ControlMismatchError(ContractValidationError):
    """Error lanzado cuando los conteos de microdatos no cuadran con cifras oficiales INEI."""


class DistrictControlDiff(BaseModel):
    """Detalle de discrepancia por distrito entre microdatos y cifras oficiales."""

    ubigeo: str
    viviendas_actual: int
    viviendas_esperado: int
    hogares_actual: int
    hogares_esperado: int
    personas_actual: int
    personas_esperado: int


class ControlReconciliationReport(BaseModel):
    """Resumen auditable de cuadratura contra `control/<dataset_id>_distritos.csv`."""

    dataset_id: str
    ccdd_filter: str | None = None
    distritos_esperados: int
    distritos_observados: int
    total_viviendas_actual: int
    total_viviendas_esperado: int
    total_hogares_actual: int
    total_hogares_esperado: int
    total_personas_actual: int
    total_personas_esperado: int
    mismatches: list[DistrictControlDiff] = Field(default_factory=list)

    @property
    def exact_match(self) -> bool:
        """Indica si hay cuadratura exacta distrito por distrito."""
        return len(self.mismatches) == 0


def _count_by_ubigeo(df: pl.DataFrame | None, count_col: str) -> pl.DataFrame:
    if df is None:
        return pl.DataFrame(schema={"ubigeo": pl.String, count_col: pl.Int64})
    return df.group_by("ubigeo").agg(pl.len().cast(pl.Int64).alias(count_col))


def reconcile_microdata_with_control(
    tables: Mapping[str, pl.DataFrame],
    control_distritos_df: pl.DataFrame,
    *,
    dataset_id: str,
    ccdd_filter: str | None = None,
    strict: bool = True,
) -> ControlReconciliationReport:
    """Compara conteos distritales de microdatos contra `control/<dataset_id>_distritos.csv`."""
    return reconcile_district_count_frames(
        viv_cnt=_count_by_ubigeo(tables.get("viviendas"), "viviendas_actual"),
        hog_cnt=_count_by_ubigeo(tables.get("hogares"), "hogares_actual"),
        per_cnt=_count_by_ubigeo(tables.get("personas"), "personas_actual"),
        control_distritos_df=control_distritos_df,
        dataset_id=dataset_id,
        ccdd_filter=ccdd_filter,
        strict=strict,
    )


def reconcile_district_count_frames(
    *,
    viv_cnt: pl.DataFrame,
    hog_cnt: pl.DataFrame,
    per_cnt: pl.DataFrame,
    control_distritos_df: pl.DataFrame,
    dataset_id: str,
    ccdd_filter: str | None = None,
    strict: bool = True,
) -> ControlReconciliationReport:
    """Compara marcos de conteos distritales agregados contra cifras oficiales INEI."""
    expected = control_distritos_df.select(
        pl.col("ubigeo_inei").alias("ubigeo"),
        pl.col("viviendas_empadronadas").cast(pl.Int64).alias("viviendas_esperado"),
        pl.col("hogares").cast(pl.Int64).alias("hogares_esperado"),
        pl.col("poblacion_censada").cast(pl.Int64).alias("personas_esperado"),
    )
    if ccdd_filter is not None:
        expected = expected.filter(pl.col("ubigeo").str.starts_with(ccdd_filter))

    joined = (
        expected.join(viv_cnt, on="ubigeo", how="full", coalesce=True)
        .join(hog_cnt, on="ubigeo", how="full", coalesce=True)
        .join(per_cnt, on="ubigeo", how="full", coalesce=True)
        .with_columns(
            pl.col("viviendas_esperado").fill_null(0),
            pl.col("hogares_esperado").fill_null(0),
            pl.col("personas_esperado").fill_null(0),
            pl.col("viviendas_actual").fill_null(0),
            pl.col("hogares_actual").fill_null(0),
            pl.col("personas_actual").fill_null(0),
        )
        .sort("ubigeo")
    )

    mismatches_df = joined.filter(
        (pl.col("viviendas_actual") != pl.col("viviendas_esperado"))
        | (pl.col("hogares_actual") != pl.col("hogares_esperado"))
        | (pl.col("personas_actual") != pl.col("personas_esperado"))
    )

    mismatches = [
        DistrictControlDiff.model_validate(row)
        for row in mismatches_df.select(
            [
                "ubigeo",
                "viviendas_actual",
                "viviendas_esperado",
                "hogares_actual",
                "hogares_esperado",
                "personas_actual",
                "personas_esperado",
            ]
        ).to_dicts()
    ]

    report = ControlReconciliationReport(
        dataset_id=dataset_id,
        ccdd_filter=ccdd_filter,
        distritos_esperados=expected.height,
        distritos_observados=int(
            joined.filter(
                (pl.col("viviendas_actual") > 0)
                | (pl.col("hogares_actual") > 0)
                | (pl.col("personas_actual") > 0)
            ).height
        ),
        total_viviendas_actual=int(joined["viviendas_actual"].sum()),
        total_viviendas_esperado=int(joined["viviendas_esperado"].sum()),
        total_hogares_actual=int(joined["hogares_actual"].sum()),
        total_hogares_esperado=int(joined["hogares_esperado"].sum()),
        total_personas_actual=int(joined["personas_actual"].sum()),
        total_personas_esperado=int(joined["personas_esperado"].sum()),
        mismatches=mismatches,
    )

    if strict and not report.exact_match:
        sample = ", ".join(m.ubigeo for m in mismatches[:5])
        raise ControlMismatchError(
            f"Cuadratura fallida para {dataset_id} (ccdd={ccdd_filter}): "
            f"{len(mismatches)} distritos no cuadran (ej. {sample})."
        )
    return report


def write_partitioned_microdata(
    tables: Mapping[str, pl.DataFrame],
    output_dir: Path,
    *,
    compression: Literal["zstd"] = "zstd",
    compression_level: int = 6,
) -> dict[str, list[Path]]:
    """Escribe microdatos ordenados y comprimidos en ZSTD bajo `micro/<tabla>/ccdd=XX/`."""
    written: dict[str, list[Path]] = {}
    for tabla in ("viviendas", "hogares", "personas"):
        df = tables.get(tabla)
        if df is None:
            continue
        sort_cols = list(KEY_COLUMNS_BY_TABLE[tabla])
        ccdd_values = sorted(df["ccdd"].unique().to_list())
        table_paths: list[Path] = []
        for ccdd in ccdd_values:
            part_dir = output_dir / tabla / f"ccdd={ccdd}"
            part_dir.mkdir(parents=True, exist_ok=True)
            out_file = part_dir / "part-0000.parquet"
            df.filter(pl.col("ccdd") == ccdd).sort(sort_cols).write_parquet(
                out_file,
                compression=compression,
                compression_level=compression_level,
            )
            table_paths.append(out_file)
        written[tabla] = table_paths
    return written
