"""Pruebas unitarias e integración para normalización ETL (`IMPL-01 §2.3`)."""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest

from geoquipu_etl.cli import _run_transform
from geoquipu_etl.contracts import ContractValidationError
from geoquipu_etl.transform import (
    ControlMismatchError,
    apply_derived_columns,
    ensure_composite_keys_and_geo_ids,
    reconcile_microdata_with_control,
)


def _sample_tables() -> dict[str, pl.DataFrame]:
    viviendas = pl.DataFrame(
        {
            "ubigeo": ["180101", "180102"],
            "ccdd": ["18", "18"],
            "id_vivienda": ["0001", "0002"],
            "varea": ["1", "2"],
            "c2p1": ["1", "9"],
            "c2p2": ["1", "4"],
        }
    )
    hogares = pl.DataFrame(
        {
            "ubigeo": ["180101", "180102"],
            "ccdd": ["18", "18"],
            "id_vivienda": ["0001", "0002"],
            "id_hogar": ["1", "1"],
        }
    )
    personas = pl.DataFrame(
        {
            "ubigeo": ["180101", "180101", "180102"],
            "ccdd": ["18", "18", "18"],
            "id_vivienda": ["0001", "0001", "0002"],
            "id_hogar": ["1", "1", "1"],
            "id_persona": ["1", "2", "1"],
            "c5p2": ["1", "2", "2"],
            "c5p41": [10, 28, 82],
            "c5p12": ["1", "2", "1"],
        }
    )
    return {"viviendas": viviendas, "hogares": hogares, "personas": personas}


def test_keys_and_referential_integrity_rejects_duplicates_and_orphans() -> None:
    tables = _sample_tables()
    norm = ensure_composite_keys_and_geo_ids(tables)
    assert norm["personas"]["geo_id"].to_list() == ["dist:180101", "dist:180101", "dist:180102"]
    assert norm["personas"]["cod_prov"].to_list() == ["1801", "1801", "1801"]

    dup_viv = pl.concat([tables["viviendas"], tables["viviendas"].head(1)])
    with pytest.raises(ContractValidationError, match="duplicadas"):
        ensure_composite_keys_and_geo_ids({**tables, "viviendas": dup_viv})

    orphan_per = tables["personas"].with_columns(pl.lit("99").alias("id_hogar"))
    with pytest.raises(ContractValidationError, match="sin hogar padre"):
        ensure_composite_keys_and_geo_ids({**tables, "personas": orphan_per})


def test_apply_derived_columns_2017_and_2025() -> None:
    tables_17 = _sample_tables()
    viv_17 = apply_derived_columns(tables_17["viviendas"], "viviendas", "censo_2017")
    assert viv_17["d_area"].to_list() == ["urbano", "rural"]
    assert viv_17["d_es_vivienda_particular"].to_list() == [True, False]
    assert viv_17["d_es_vivienda_ocupada_presentes"].to_list() == [True, False]

    per_17 = apply_derived_columns(tables_17["personas"], "personas", "censo_2017")
    assert per_17["d_sexo"].to_list() == ["hombre", "mujer", "mujer"]
    assert per_17["d_grupo_quinquenal"].to_list() == ["10-14", "25-29", "80+"]
    assert per_17["d_grupo_edad_funcional"].to_list() == ["00-14", "15-64", "65+"]
    assert per_17["d_mayor_15"].to_list() == [False, True, True]
    assert per_17["d_es_alfabeta_15m"].to_list() == [None, False, True]

    viv_25 = apply_derived_columns(
        pl.DataFrame(
            {
                "ubigeo": ["180107"],
                "ccdd": ["18"],
                "id_vivienda": ["1"],
                "area": ["1"],
                "ns1p14p15": ["2"],
                "s1_p16": ["3"],
            }
        ),
        "viviendas",
        "censo_2025",
    )
    assert viv_25["d_area"].to_list() == ["urbano"]
    assert viv_25["d_es_vivienda_particular"].to_list() == [True]
    assert viv_25["d_es_vivienda_ocupada_presentes"].to_list() == [True]

    per_25 = apply_derived_columns(
        pl.DataFrame(
            {
                "ubigeo": ["180107"],
                "ccdd": ["18"],
                "id_vivienda": ["1"],
                "id_hogar": ["1"],
                "id_persona": ["1"],
                "s5_p2": ["2"],
                "s5_p3": [22],
                "s5_p14": ["1"],
            }
        ),
        "personas",
        "censo_2025",
    )
    assert per_25["d_sexo"].to_list() == ["mujer"]
    assert per_25["d_grupo_quinquenal"].to_list() == ["20-24"]
    assert per_25["d_es_alfabeta_15m"].to_list() == [True]


def test_control_reconciliation_and_cli_transform(tmp_path: Path) -> None:
    tables = _sample_tables()
    ctrl_ok = pl.DataFrame(
        {
            "dataset_id": ["censo_2017", "censo_2017"],
            "geo_level": ["distrito", "distrito"],
            "ubigeo_inei": ["180101", "180102"],
            "nombre": ["Moquegua", "Carumas"],
            "viviendas_empadronadas": [1, 1],
            "hogares": [1, 1],
            "poblacion_censada": [2, 1],
            "fuente": ["test", "test"],
        }
    )
    report = reconcile_microdata_with_control(
        tables, ctrl_ok, dataset_id="censo_2017", ccdd_filter="18", strict=True
    )
    assert report.exact_match is True
    assert report.total_personas_actual == 3

    ctrl_bad = ctrl_ok.with_columns(
        pl.when(pl.col("ubigeo_inei") == "180101")
        .then(99)
        .otherwise(pl.col("poblacion_censada"))
        .alias("poblacion_censada")
    )
    with pytest.raises(ControlMismatchError):
        reconcile_microdata_with_control(
            tables, ctrl_bad, dataset_id="censo_2017", ccdd_filter="18", strict=True
        )

    staging_dir = tmp_path / "staging" / "censo_2017"
    (staging_dir / "micro").mkdir(parents=True)
    ctrl_ok.write_parquet(staging_dir / "control_distritos.parquet")
    for tabla, df in tables.items():
        df.write_parquet(staging_dir / "micro" / f"{tabla}.parquet")

    summary = _run_transform("censo_2017", ccdd="18", staging_dir=staging_dir, strict_control=True)
    assert summary["status"] == "ok"
    part_per = staging_dir / "micro" / "personas" / "ccdd=18" / "part-0000.parquet"
    assert part_per.is_file()
    read_back = pl.read_parquet(part_per)
    assert "d_grupo_quinquenal" in read_back.columns
    assert read_back["geo_id"].to_list() == ["dist:180101", "dist:180101", "dist:180102"]
