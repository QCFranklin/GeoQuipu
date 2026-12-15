"""Pruebas unitarias y de propiedades para `geoquipu_stats_classic` [VER-01 §3.2]."""

from __future__ import annotations

import json
import math
from pathlib import Path

import polars as pl
import pytest
from hypothesis import given
from hypothesis import strategies as st

from geoquipu_core import AnalysisContext, AnalysisPreconditionFailedError, QualityFlag
from geoquipu_semantic.executor import wilson_ci_95
from geoquipu_stats_classic import (
    EmpiricalBayesParams,
    SurveyDesignSpec,
    SurveyEstimateParams,
    WilsonParams,
    empirical_bayes,
    estimate_classic_cost,
    estimate_survey,
    wilson_ci,
    wilson_proportion_ci,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures"
GOLDEN_DIR = REPO_ROOT / "tests" / "golden"


def test_wilson_matches_golden_and_semantic_executor() -> None:
    """VER-01 S-01: paridad exacta contra oráculo de Wilson y executor semántico."""
    golden = json.loads((GOLDEN_DIR / "wilson_golden.json").read_text(encoding="utf-8"))
    for case in golden:
        est, low, high = wilson_proportion_ci(case["num"], case["den"], confidence=0.95)
        assert est == pytest.approx(case["estimate"], abs=1e-9)
        assert low == pytest.approx(case["ci_low"], abs=1e-9)
        assert high == pytest.approx(case["ci_high"], abs=1e-9)
        sem_low, sem_high = wilson_ci_95(case["num"], case["den"])
        assert low == pytest.approx(sem_low, abs=1e-12)
        assert high == pytest.approx(sem_high, abs=1e-12)

    df = pl.DataFrame(
        {
            "geo_id": [c["id"] for c in golden],
            "num": [c["num"] for c in golden],
            "den": [c["den"] for c in golden],
        }
    )
    res = wilson_ci(df, WilsonParams(per=100.0))
    assert res.summary.operation == "wilson_ci"
    assert res.summary.n_units == len(golden)
    assert res.summary.n_suppressed == 0
    assert res.summary.n_low_reliability == 1  # caso_pequeno den=20 < 30
    assert res.provenance.statistical_methods == ["wilson_ci"]
    assert res.cache_key is not None
    assert res.cost_estimate is not None and res.cost_estimate.mode == "sync"

    by_id = {row.geo_id: row for row in res.values}
    for case in golden:
        row = by_id[case["id"]]
        assert not row.suppressed
        assert row.estimate == pytest.approx(case["estimate"] * 100.0, abs=1e-9)
        assert row.ci_low == pytest.approx(case["ci_low"] * 100.0, abs=1e-9)
        assert row.ci_high == pytest.approx(case["ci_high"] * 100.0, abs=1e-9)
    assert QualityFlag.LOW_RELIABILITY in by_id["caso_pequeno"].quality_flags
    assert any("baja confiabilidad" in w for w in res.warnings)


@given(
    den=st.integers(min_value=1, max_value=100_000),
    frac=st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False),
    confidence=st.floats(min_value=0.80, max_value=0.999, allow_nan=False, allow_infinity=False),
)
def test_wilson_proportion_properties(den: int, frac: float, confidence: float) -> None:
    """VER-01 S-01: intervalos siempre en [0, 1], contienen p_hat y se estrechan con n."""
    num = float(round(frac * den))
    p_hat, low, high = wilson_proportion_ci(num, float(den), confidence=confidence)
    assert 0.0 <= low <= p_hat <= high <= 1.0

    _, low_big, high_big = wilson_proportion_ci(num * 10.0, float(den * 10), confidence=confidence)
    assert (high_big - low_big) <= (high - low) + 1e-12


def test_wilson_suppression_and_validation_errors() -> None:
    df = pl.DataFrame(
        {
            "geo_id": ["dist:010101", "dist:010102", "dist:010103", "dist:010104"],
            "nombre": ["A", "B", "C", "D"],
            "num": [3.0, 0.0, None, 15.0],
            "den": [8.0, 0.0, 25.0, 25.0],
        }
    )
    res = wilson_ci(df, context=AnalysisContext(min_cell=10))
    assert res.summary.n_suppressed == 3
    assert res.summary.n_valid == 1
    assert res.summary.n_low_reliability == 1
    assert res.values[0].suppressed is True
    assert res.values[0].estimate is None
    assert res.values[1].quality_flags == [QualityFlag.SUPPRESSED]
    assert res.values[3].quality_flags == [QualityFlag.LOW_RELIABILITY]

    with pytest.raises(AnalysisPreconditionFailedError):
        wilson_ci(pl.DataFrame({"geo_id": ["x"], "num": [10.0], "den": [5.0]}))

    with pytest.raises(AnalysisPreconditionFailedError):
        wilson_ci(pl.DataFrame({"geo_id": ["x"], "num": [1.0]}))

    with pytest.raises(AnalysisPreconditionFailedError):
        wilson_ci([])

    with pytest.raises(ValueError):
        wilson_proportion_ci(1.0, 0.0)
    with pytest.raises(ValueError):
        wilson_proportion_ci(5.0, 10.0, confidence=1.2)
    with pytest.raises(ValueError):
        wilson_proportion_ci(math.nan, 10.0)


def test_empirical_bayes_golden_and_shrinkage_invariants() -> None:
    """VER-01 S-02: paridad exacta contra golden Marshall EB y propiedades de contracción."""
    df = pl.read_parquet(FIXTURES_DIR / "moq_cusco_distritos_2017.parquet")
    golden = json.loads((GOLDEN_DIR / "empirical_bayes_golden.json").read_text(encoding="utf-8"))

    res = empirical_bayes(
        df,
        EmpiricalBayesParams(
            num_col="hogares",
            den_col="pob_censada",
            by_parent=False,
        ),
    )
    assert res.summary.n_units == golden["n_units"]
    assert res.summary.n_groups == 1
    assert res.summary.groups[0].prior_mean == pytest.approx(golden["prior_mean"], abs=1e-9)
    assert res.summary.groups[0].prior_variance == pytest.approx(
        golden["prior_variance"], abs=1e-9
    )

    by_id = {row.geo_id: row for row in res.values}
    for exp in golden["rows"]:
        row = by_id[exp["geo_id"]]
        assert row.raw_rate == pytest.approx(exp["raw_rate"], abs=1e-9)
        assert row.eb_rate == pytest.approx(exp["eb_rate"], abs=1e-9)
        assert row.shrinkage_weight == pytest.approx(exp["weight"], abs=1e-9)
        assert row.eb_rate is not None and row.raw_rate is not None and row.prior_mean is not None
        lo = min(row.raw_rate, row.prior_mean) - 1e-12
        hi = max(row.raw_rate, row.prior_mean) + 1e-12
        assert lo <= row.eb_rate <= hi


def test_empirical_bayes_by_parent_zero_var_and_edge_cases() -> None:
    df = pl.read_parquet(FIXTURES_DIR / "moq_cusco_distritos_2017.parquet")
    res_grouped = empirical_bayes(
        df,
        EmpiricalBayesParams(
            parent_col="cod_dpto",
            num_col="hogares",
            den_col="pob_censada",
            by_parent=True,
        ),
    )
    assert res_grouped.summary.n_groups == 2
    assert {g.group_id for g in res_grouped.summary.groups} == {"08", "18"}

    # Población grande -> w_i se acerca a 1 mientras población chica se contrae más
    synthetic = [
        {"geo_id": "d1", "parent_geo_id": "p1", "num": 8.0, "den": 20.0},
        {"geo_id": "d2", "parent_geo_id": "p1", "num": 5000.0, "den": 10000.0},
        {"geo_id": "d3", "parent_geo_id": "p1", "num": 500.0, "den": 5000.0},
        {"geo_id": "d4", "parent_geo_id": "p1", "num": 1.0, "den": 4.0},
    ]
    res_syn = empirical_bayes(synthetic, context=AnalysisContext(min_cell=10))
    by_id = {r.geo_id: r for r in res_syn.values}
    assert by_id["d4"].suppressed is True
    assert by_id["d4"].eb_rate is None
    assert (by_id["d2"].shrinkage_weight or 0.0) > (by_id["d1"].shrinkage_weight or 1.0)
    assert QualityFlag.LOW_RELIABILITY in by_id["d1"].quality_flags

    # Sin columna padre: fallback a prior global con warning explícito
    res_noparent = empirical_bayes(
        [
            {"geo_id": "a", "num": 10.0, "den": 100.0},
            {"geo_id": "b", "num": 20.0, "den": 100.0},
        ],
        EmpiricalBayesParams(parent_col="inexistente", by_parent=True),
    )
    assert any("prior global" in w for w in res_noparent.warnings)

    # Varianza cero: tasas idénticas convergen exactamente a la media del prior
    res_zero = empirical_bayes(
        [
            {"geo_id": "a", "num": 25.0, "den": 100.0},
            {"geo_id": "b", "num": 50.0, "den": 200.0},
        ],
        EmpiricalBayesParams(by_parent=False),
    )
    assert res_zero.summary.groups[0].prior_variance == 0.0
    assert all(r.eb_rate == pytest.approx(0.25) for r in res_zero.values)
    assert any("Varianza entre áreas estimada en 0" in w for w in res_zero.warnings)

    # Todas suprimidas -> error de precondición
    with pytest.raises(AnalysisPreconditionFailedError):
        empirical_bayes([{"geo_id": "s1", "num": 1.0, "den": 5.0}])


def test_estimate_classic_cost() -> None:
    c1 = estimate_classic_cost("wilson_ci", 100_000)
    assert c1.mode == "sync" and c1.max_sync_units is None

    c2 = estimate_classic_cost("pca_mca", 50_001)
    assert c2.mode == "job" and c2.max_sync_units == 50_000

    with pytest.raises(AnalysisPreconditionFailedError):
        estimate_classic_cost("wilson_ci", -1)
    with pytest.raises(AnalysisPreconditionFailedError):
        estimate_classic_cost("operacion_desconocida", 100)


def test_survey_design_against_taylor_golden_and_cv_flags() -> None:
    golden = json.loads((GOLDEN_DIR / "survey_enaho_golden.json").read_text(encoding="utf-8"))
    df = pl.DataFrame(golden["rows"])
    ctx = AnalysisContext(dataset_id="enaho_2024", geo_level="departamento", min_cell=5)
    design = SurveyDesignSpec(psu_col="conglome", strata_col="estrato", weight_col="factor07")

    res_mean = estimate_survey(
        df, design, SurveyEstimateParams(estimator="mean", value_col="ingreso"), context=ctx
    )
    by_id_m = {r.geo_id: r for r in res_mean.values}
    for exp in golden["mean_ingreso"]:
        row = by_id_m[exp["geo_id"]]
        assert row.estimate == pytest.approx(exp["estimate"], rel=1e-6)
        assert row.se == pytest.approx(exp["se"], rel=1e-4)
        assert row.cv_pct == pytest.approx(exp["cv_pct"], rel=1e-4)

    res_prop = estimate_survey(
        df,
        design,
        SurveyEstimateParams(
            estimator="proportion",
            value_col="pobre",
            positive_value=1,
            display_multiplier=100.0,
        ),
        context=ctx,
    )
    by_id_p = {r.geo_id: r for r in res_prop.values}
    for exp in golden["prop_pobre"]:
        row = by_id_p[exp["geo_id"]]
        assert row.estimate == pytest.approx(exp["estimate"], rel=1e-6)
        assert row.display_estimate == pytest.approx(exp["estimate"] * 100.0, rel=1e-5)
        assert row.se is not None and row.se == pytest.approx(exp["se"] * 100.0, rel=1e-4)
        assert row.cv_pct is not None and row.cv_pct == pytest.approx(exp["cv_pct"], rel=1e-4)
    assert QualityFlag.CV_REFERENCIAL in by_id_p["dpto:08"].quality_flags
    assert QualityFlag.CV_NO_CONFIABLE in by_id_p["dpto:15"].quality_flags

    res_ratio = estimate_survey(
        df,
        design,
        SurveyEstimateParams(
            estimator="ratio", value_col="ingreso", denominator_col="miembros"
        ),
        context=ctx,
    )
    by_id_r = {r.geo_id: r for r in res_ratio.values}
    for exp in golden["ratio_ingreso_per_capita"]:
        row = by_id_r[exp["geo_id"]]
        assert row.estimate == pytest.approx(exp["estimate"], rel=1e-6)
        assert row.se == pytest.approx(exp["se"], rel=1e-4)

    res_tot = estimate_survey(
        df, design, SurveyEstimateParams(estimator="total", value_col="ingreso"), context=ctx
    )
    by_id_t = {r.geo_id: r for r in res_tot.values}
    for exp in golden["total_ingreso"]:
        row = by_id_t[exp["geo_id"]]
        assert row.estimate == pytest.approx(exp["estimate"], rel=1e-6)
        assert row.se == pytest.approx(exp["se"], rel=1e-4)

    # Mediana ponderada + política de supresión por muestra pequeña
    res_med = estimate_survey(
        df,
        design,
        SurveyEstimateParams(estimator="median", value_col="ingreso", domain_col=None),
        context=AnalysisContext(
            dataset_id="enaho_2024", geo_level="pais", territory_scope="pais:PER", min_cell=5
        ),
    )
    assert len(res_med.values) == 1
    assert res_med.values[0].geo_id == "pais:PER"
    assert res_med.values[0].estimate is not None and res_med.values[0].estimate > 0

    res_sup = estimate_survey(
        df,
        design,
        SurveyEstimateParams(estimator="mean", value_col="ingreso"),
        context=AnalysisContext(dataset_id="enaho_2024", geo_level="departamento", min_cell=20),
    )
    assert all(r.suppressed for r in res_sup.values)
    assert res_sup.summary.n_suppressed == 2
