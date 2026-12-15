"""Pruebas unitarias de la capa semántica (`IMPL-02 §2.1-§2.3`, `VER-01`)."""

from __future__ import annotations

import shutil
from pathlib import Path

import duckdb
import polars as pl
import pytest

from geoquipu_core import (
    AnalysisPreconditionFailedError,
    DatasetNotFoundError,
    GeoLevel,
    MetricNotAvailableError,
    MetricNotFoundError,
    QualityFlag,
)
from geoquipu_etl.publish.manifest import build_flat_projections
from geoquipu_etl.transform import (
    apply_derived_columns,
    build_metric_aggregates,
    ensure_composite_keys_and_geo_ids,
)
from geoquipu_semantic import (
    compile_metric,
    default_catalog_dir,
    execute_metric_duckdb,
    export_json_schemas,
    load_catalog,
    load_variable_dictionaries,
    validate_catalog,
    wilson_ci_95,
)


def test_catalog_loads_all_30_mvp_metrics_and_validates() -> None:
    cat = load_catalog()
    dicts = load_variable_dictionaries()
    errors = validate_catalog(cat, dictionaries=dicts, check_dictionaries=True)
    assert errors == []
    assert len(cat.metrics) == 30
    assert set(cat.censuses) == {"censo_2017", "censo_2025"}
    assert "2017_2025" in cat.metric_crosswalks
    assert len(cat.metric_crosswalks["2017_2025"].entries) == 30


def test_catalog_validator_rejects_nonexistent_inei_variable(tmp_path: Path) -> None:
    cat_copy = tmp_path / "catalog"
    shutil.copytree(default_catalog_dir(), cat_copy)

    viv_yml = cat_copy / "metrics" / "vivienda.yml"
    viv_text = viv_yml.read_text(encoding="utf-8").replace(
        'vars_required: ["c2p6"]',
        'vars_required: ["c2p999_falsa"]',
        1,
    )
    viv_yml.write_text(viv_text, encoding="utf-8")
    cat = load_catalog(cat_copy)
    dicts = load_variable_dictionaries(cat_copy)
    errors = validate_catalog(cat, dictionaries=dicts, check_dictionaries=True)
    assert any("c2p999_falsa" in err for err in errors)


def test_catalog_validator_rejects_unsafe_sql_and_missing_vars(tmp_path: Path) -> None:
    cat_copy = tmp_path / "catalog"
    shutil.copytree(default_catalog_dir(), cat_copy)
    viv_yml = cat_copy / "metrics" / "vivienda.yml"
    # Inject undeclared variable in SQL
    bad_text = viv_yml.read_text(encoding="utf-8").replace(
        'numerator: "c2p6 = 1"',
        'numerator: "c2p6 = 1 AND var_oculta = 1"',
        1,
    )
    viv_yml.write_text(bad_text, encoding="utf-8")
    cat = load_catalog(cat_copy)
    dicts = load_variable_dictionaries(cat_copy)
    errors = validate_catalog(cat, dictionaries=dicts, check_dictionaries=True)
    assert any("var_oculta" in err for err in errors)

    # Inject subquery AST
    viv_yml2 = cat_copy / "metrics" / "vivienda.yml"
    viv_yml2.write_text(
        viv_yml2.read_text(encoding="utf-8").replace(
            'numerator: "c2p6 = 1 AND var_oculta = 1"',
            'numerator: "c2p6 IN (SELECT 1)"',
            1,
        ),
        encoding="utf-8",
    )
    cat2 = load_catalog(cat_copy)
    errors2 = validate_catalog(cat2, dictionaries=dicts, check_dictionaries=True)
    assert any("no permitido" in err for err in errors2)


def test_export_json_schemas(tmp_path: Path) -> None:
    written = export_json_schemas(tmp_path / "schema")
    assert {p.name for p in written} == {
        "metric.schema.json",
        "census.schema.json",
        "metric_crosswalk.schema.json",
    }
    for p in written:
        assert p.stat().st_size > 200


def test_compiler_isolates_dataset_and_validates_errors() -> None:
    cat = load_catalog()

    census_metrics = [
        m_id
        for m_id, m_spec in cat.metrics.items()
        if "censo_2017" in m_spec.datasets and "censo_2025" in m_spec.datasets
    ]
    assert len(census_metrics) == 30
    for m_id in census_metrics:
        for ds_id in ("censo_2017", "censo_2025"):
            for dialect in ("clickhouse", "duckdb"):
                for mode in ("microdata", "aggregated"):
                    compiled = compile_metric(
                        cat,
                        ds_id,
                        m_id,
                        GeoLevel.DISTRITO,
                        parent_geo_id="dpto:18",
                        dialect=dialect,  # type: ignore[arg-type]
                        mode=mode,  # type: ignore[arg-type]
                    )
                    assert f"dataset_id = '{ds_id}'" in compiled.sql
                    assert " JOIN " not in compiled.sql.upper()

    with pytest.raises(DatasetNotFoundError):
        compile_metric(cat, "censo_1993", "viv_agua_red_publica", GeoLevel.DEPARTAMENTO)
    with pytest.raises(MetricNotFoundError):
        compile_metric(cat, "censo_2017", "metrica_inexistente", GeoLevel.DEPARTAMENTO)
    with pytest.raises(MetricNotAvailableError):
        compile_metric(cat, "censo_2017", "viv_agua_red_publica", GeoLevel.H3_R7)
    with pytest.raises(AnalysisPreconditionFailedError):
        compile_metric(
            cat,
            "censo_2017",
            "viv_agua_red_publica",
            GeoLevel.DISTRITO,
            parent_geo_id="invalid",
        )

    for lvl, parent in (
        (GeoLevel.PAIS, None),
        (GeoLevel.DEPARTAMENTO, "pais:PER"),
        (GeoLevel.PROVINCIA, "dpto:18"),
        (GeoLevel.DISTRITO, "prov:1801"),
    ):
        comp_auto = compile_metric(
            cat,
            "censo_2017",
            "viv_agua_red_publica",
            lvl,
            parent_geo_id=parent,
            mode="auto",
        )
        assert comp_auto.mode == "aggregated"
        assert "metric_agregados" in comp_auto.sql


def test_wilson_ci_and_duckdb_parity_all_30_metrics(tmp_path: Path) -> None:
    lo, hi = wilson_ci_95(50.0, 100.0)
    assert lo is not None and hi is not None
    assert abs(lo - 0.4038) < 1e-3
    assert abs(hi - 0.5962) < 1e-3
    assert wilson_ci_95(0.0, 0.0) == (None, None)

    cat = load_catalog()
    olap_dir = tmp_path / "olap"
    agg_dir = tmp_path / "agg"

    # 35 viviendas en 180101 (>= 30 -> confiable) y 2 en 180102 (< 10 -> suprimida),
    # cubriendo todas las variables de 2017 para probar paridad exacta en todas las métricas.
    n_1 = 35
    n_2 = 2
    n_v = n_1 + n_2
    viv_ubigeos = ["180101"] * n_1 + ["180102"] * n_2
    viv_ids = [f"{i+1:04d}" for i in range(n_v)]

    viv_raw = pl.DataFrame(
        {
            "ubigeo": viv_ubigeos,
            "ccdd": ["18"] * n_v,
            "id_vivienda": viv_ids,
            "varea": ["1"] * n_v,
            "c2p1": ["1" if i % 5 != 4 else "6" for i in range(n_v)],
            "c2p2": ["1"] * n_v,
            "c2p3": ["1" if i % 2 == 0 else "3" for i in range(n_v)],
            "c2p5": ["5" if i % 3 == 0 else "6" for i in range(n_v)],
            "c2p6": ["1" if i % 3 == 0 else ("2" if i % 3 == 1 else "5") for i in range(n_v)],
            "c2p7": ["1" if i % 2 == 0 else "2" for i in range(n_v)],
            "c2p10": ["1" if i % 3 == 0 else ("7" if i % 3 == 1 else "5") for i in range(n_v)],
            "c2p11": ["1" if i % 4 != 3 else "2" for i in range(n_v)],
            "c2p12": [1 if i % 3 == 0 else 4 for i in range(n_v)],
            "c2p13": ["3" if i % 2 == 0 else "1" for i in range(n_v)],
        }
    )
    hog_raw = pl.DataFrame(
        {
            "ubigeo": viv_ubigeos,
            "ccdd": ["18"] * n_v,
            "id_vivienda": viv_ids,
            "id_hogar": ["1"] * n_v,
            "hnrohog": ["1"] * n_v,
            "sexjef": ["2" if i % 2 == 0 else "1" for i in range(n_v)],
            "c3p11": ["0"] * n_v,
            "c3p12": ["1" if i % 2 == 0 else "0" for i in range(n_v)],
            "c3p13": ["0"] * n_v,
            "c3p14": ["0"] * n_v,
            "c3p15": ["1" if i % 2 == 1 else "0" for i in range(n_v)],
            "c3p16": ["0"] * n_v,
            "c3p17": ["0"] * n_v,
            "c3p18": ["0"] * n_v,
            "c3p29": ["1" if i % 3 == 0 else "2" for i in range(n_v)],
            "c3p213": ["1" if i % 2 == 0 else "2" for i in range(n_v)],
        }
    )

    # 2 personas por vivienda (y 4 cada 3 viviendas para hacinamiento y NBI 4 con niño sin asistir)
    per_records: list[dict[str, object]] = []
    for i, (ubi, vid) in enumerate(zip(viv_ubigeos, viv_ids, strict=True)):
        count_p = 4 if i % 3 == 0 else 2
        for pid in range(1, count_p + 1):
            age = 10 if pid == 1 else (70 if pid == 2 else (28 if pid == 3 else 4))
            att = "2" if (age == 10 and i % 4 == 0) else "1"
            per_records.append(
                {
                    "ubigeo": ubi,
                    "ccdd": "18",
                    "id_vivienda": vid,
                    "id_hogar": "1",
                    "id_persona": str(pid),
                    "c5p2": "2" if pid % 2 == 0 else "1",
                    "c5p41": age,
                    "c5p6": "3" if i % 5 == 0 else "2",
                    "c5p10a": "5" if pid != 4 else "1",
                    "c5p11": "1" if i % 3 == 0 else "10",
                    "c5p12": "2" if (age >= 15 and i % 6 == 0) else "1",
                    "c5p13niv": "9" if (age >= 25 and i % 2 == 0) else "4",
                    "c5p14": att,
                    "c5p25": "1" if i % 2 == 0 else "7",
                    "c5p81": "1" if i % 2 == 0 else "0",
                    "c5p86": "1" if i % 5 == 0 else "0",
                    "c5p97": "0" if i % 7 == 0 else "1",
                }
            )
    per_raw = pl.DataFrame(per_records)

    micro_dir = tmp_path / "micro"
    from geoquipu_etl.transform import write_partitioned_microdata

    tables = ensure_composite_keys_and_geo_ids(
        {"viviendas": viv_raw, "hogares": hog_raw, "personas": per_raw}
    )
    enriched = {t: apply_derived_columns(df, t, "censo_2017") for t, df in tables.items()}
    write_partitioned_microdata(enriched, micro_dir)

    flat_paths = build_flat_projections(micro_dir, olap_dir, dataset_id="censo_2017")
    assert set(flat_paths) == {"viviendas", "hogares_flat", "personas_flat"}

    metric_agg_path = build_metric_aggregates(
        "censo_2017",
        olap_dir=olap_dir,
        agg_dir=agg_dir,
    )
    assert metric_agg_path is not None and metric_agg_path.is_file()

    conn = duckdb.connect(":memory:")
    try:
        for tbl, pq in flat_paths.items():
            conn.execute(f"CREATE VIEW {tbl} AS SELECT * FROM read_parquet('{pq.as_posix()}')")
        conn.execute(
            f"CREATE VIEW metric_agregados AS SELECT * FROM "
            f"read_parquet('{metric_agg_path.as_posix()}')"
        )

        # Verificar paridad exacta en las 30 métricas censales entre microdata y metric_agregados
        census_2017_metrics = [
            m_id
            for m_id, m_spec in cat.metrics.items()
            if "censo_2017" in m_spec.datasets and m_spec.datasets["censo_2017"].disponible
        ]
        assert len(census_2017_metrics) == 30
        for m_id in census_2017_metrics:
            res_mic = execute_metric_duckdb(
                cat, conn, "censo_2017", m_id, GeoLevel.DISTRITO, mode="microdata"
            )
            res_agg = execute_metric_duckdb(
                cat, conn, "censo_2017", m_id, GeoLevel.DISTRITO, mode="aggregated"
            )
            assert res_mic.provenance.n_units == res_agg.provenance.n_units == 2
            # dist:180102 tiene 4 viviendas/hogares y <= 8 personas -> debe suprimirse en todas!
            c180102 = next(r for r in res_mic.rows if r.geo_id == "dist:180102")
            assert c180102.suppressed is True
            assert c180102.value is None
            assert c180102.num is None
            assert QualityFlag.SUPPRESSED in c180102.quality_flags

            c180101_m = next(r for r in res_mic.rows if r.geo_id == "dist:180101")
            c180101_a = next(r for r in res_agg.rows if r.geo_id == "dist:180101")
            assert c180101_m.num == pytest.approx(c180101_a.num)
            assert c180101_m.den == pytest.approx(c180101_a.den)
            assert c180101_m.value == pytest.approx(c180101_a.value)
            assert c180101_m.ci_low == pytest.approx(c180101_a.ci_low)
            assert c180101_m.ci_high == pytest.approx(c180101_a.ci_high)
    finally:
        conn.close()


def test_semantic_cli_and_validator_refs(tmp_path: Path) -> None:
    from geoquipu_semantic.cli import main as catalog_cli_main

    assert catalog_cli_main(["check", "--skip-dictionaries"]) == 0

    cat_copy = tmp_path / "catalog"
    shutil.copytree(default_catalog_dir(), cat_copy)
    assert catalog_cli_main(["check", "--catalog-dir", str(cat_copy), "--export-schemas"]) == 0

    viv_yml = cat_copy / "metrics" / "vivienda.yml"
    viv_yml.write_text(
        viv_yml.read_text(encoding="utf-8").replace(
            "nota_universo_vivienda", "nota_inexistente", 1
        ),
        encoding="utf-8",
    )
    assert catalog_cli_main(["check", "--catalog-dir", str(cat_copy)]) == 1


def test_all_30_metrics_include_plain_language_and_synonyms() -> None:
    cat = load_catalog()
    assert len(cat.metrics) == 30
    for metric_id, metric in cat.metrics.items():
        assert len(metric.sinonimos) >= 2, f"{metric_id} sin suficientes sinónimos"
        assert metric.plain_explanation, f"{metric_id} sin plain_explanation"
        assert len(metric.decision_use_cases) >= 1, f"{metric_id} sin decision_use_cases"
