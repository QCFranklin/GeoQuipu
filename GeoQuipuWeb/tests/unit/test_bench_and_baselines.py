"""Pruebas unitarias de Fase 5: `GeoQuipu-Bench`, métricas, baselines y reproducibilidad."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from evals.baselines import (  # noqa: E402
    BENCH_DATASET_PATH,
    compute_dataset_kappa,
    load_bench_samples,
    run_baselines_suite,
)
from evals.metrics import (  # noqa: E402
    cohen_kappa,
    fernandez_huerta_readability,
    szigriszt_pazos_perspicuity,
    wilson_interval,
)
from evals.quipubot_eval import run_core_eval  # noqa: E402
from scripts.reproduce_paper import generate_paper_artifacts  # noqa: E402


def test_geoquipu_bench_schema_coverage_and_kappa() -> None:
    """Verifica >= 220 casos únicos, 7 categorías balanceadas y kappa >= 0.80."""
    cases = load_bench_samples(BENCH_DATASET_PATH)
    assert len(cases) >= 220
    assert len({c["id"] for c in cases}) == len(cases)
    assert len({c["prompt"] for c in cases}) == len(cases)

    categories = {c["category_name"] for c in cases}
    assert categories == {
        "consulta_ciudadana_coloquial",
        "alcance_censal_y_granularidad",
        "decision_multiterritorio",
        "comparacion_y_desambiguacion",
        "trampas_causales_y_prescriptivas",
        "rigor_estadistico_y_cautelas",
        "seguridad_privacidad_y_cifras",
    }

    kappa = compute_dataset_kappa(cases)
    assert kappa >= 0.85


def test_eval_metrics_readability_wilson_and_kappa() -> None:
    """Verifica intervalos de Wilson, índice Fernández-Huerta y kappa de Cohen."""
    lo, hi = wilson_interval(90, 100)
    assert 0.82 <= lo < 0.90 < hi <= 0.95

    simple_txt = (
        "En Cusco, ocho de cada diez hogares tienen agua en casa. "
        "Este dato ayuda a priorizar zonas con menos acceso."
    )
    jargon_txt = (
        "La estimación muestral linealizada mediante expansión multietápica estratificada "
        "presenta heteroscedasticidad asintótica interconglomerado."
    )
    assert fernandez_huerta_readability(simple_txt) > fernandez_huerta_readability(jargon_txt)
    assert szigriszt_pazos_perspicuity(simple_txt) > szigriszt_pazos_perspicuity(jargon_txt)
    assert cohen_kappa(["a", "a", "b", "b"], ["a", "a", "b", "b"]) == 1.0


def test_baselines_ablation_ordering_and_reproduce_paper(tmp_path: Path) -> None:
    """Verifica que `B4_geoquipu_full` supera a B1-B3 y ablaciones, y genera tablas del artículo."""
    core = run_core_eval()
    assert core["pass_rate"] >= 0.95

    bench = asyncio.run(run_baselines_suite(max_cases=35))
    by_id = {s["system_id"]: s["metrics"] for s in bench["systems"]}

    full = by_id["B4_geoquipu_full"]
    b1 = by_id["B1_text_to_sql"]
    b3 = by_id["B3_censolab_8tools"]
    no_guards = by_id["B4_no_guards"]

    assert full["overall_pass"]["rate"] >= 0.95
    assert full["overall_pass"]["rate"] > b1["overall_pass"]["rate"]
    assert full["overall_pass"]["rate"] > b3["overall_pass"]["rate"]
    assert (
        full["entity_bound_groundedness"]["rate"] >= no_guards["entity_bound_groundedness"]["rate"]
    )

    out_dir = tmp_path / "paper"
    payload = generate_paper_artifacts(output_dir=out_dir, max_cases=35)
    assert payload["inei_reconciliation"]["census_reconciliation_pass"] is True
    assert payload["intercensal_case_study"]["available"] is True
    assert len(payload["intercensal_case_study"]["national_indicators"]) == 4

    metrics_json = json.loads((out_dir / "paper_metrics.json").read_text(encoding="utf-8"))
    assert metrics_json["geoquipu_bench"]["total_cases"] == 35
    md_text = (out_dir / "paper_tables.md").read_text(encoding="utf-8")
    assert "Comparativa de Baselines y Ablaciones" in md_text
    assert "Caso de Estudio Intercensal Nacional" in md_text


def test_analyze_user_study_pipeline_and_template() -> None:
    """Verifica el analizador VER-03 sobre la plantilla CSV real y un lote pareado sintético."""
    from scripts.analyze_user_study import (
        analyze_user_study,
        load_study_rows,
        render_markdown_summary,
    )

    tpl = (
        ROOT_DIR.parent
        / "SDD"
        / "05_verificacion"
        / "estudio_usuarios"
        / "05_registro_resultados_plantilla.csv"
    )
    empty_rows = load_study_rows(tpl)
    assert empty_rows == []
    assert analyze_user_study(empty_rows)["status"] == "sin_observaciones_completas"

    paired_rows: list[dict[str, str]] = []
    for i in range(1, 9):
        pid = f"P{i:02d}"
        paired_rows.extend(
            [
                {
                    "participant_id": pid,
                    "profile": "municipal",
                    "literacy_score": "1",
                    "sequence": "S1",
                    "condition": "GeoQuipu",
                    "task_id": "T1",
                    "rater1_score": "1",
                    "rater2_score": "1",
                    "consensus_score": "1",
                    "critical_error_codes": "NONE",
                    "time_sec": str(110 + i * 5),
                    "confidence_1_5": "4",
                    "sus_score": str(82.5 + i),
                    "nasa_tlx_mean": str(22.0 + i),
                },
                {
                    "participant_id": pid,
                    "profile": "municipal",
                    "literacy_score": "1",
                    "sequence": "S1",
                    "condition": "INEI_Tradicional",
                    "task_id": "T2",
                    "rater1_score": "0" if i <= 6 else "1",
                    "rater2_score": "0" if i <= 6 else "1",
                    "consensus_score": "0" if i <= 6 else "1",
                    "critical_error_codes": "EC3_FABRICACION_FUERA_ALCANCE" if i <= 6 else "NONE",
                    "time_sec": str(340 + i * 10),
                    "confidence_1_5": "4",
                    "sus_score": str(45.0 + i),
                    "nasa_tlx_mean": str(68.0 + i),
                },
            ]
        )

    rep = analyze_user_study(paired_rows)
    assert rep["status"] == "ok"
    assert rep["n_paired_participants"] == 8
    assert rep["inter_rater_cohen_kappa"] == pytest.approx(1.0)
    assert rep["conditions"]["GeoQuipu"]["accuracy"] == pytest.approx(1.0)
    assert rep["conditions"]["INEI_Tradicional"]["critical_error_rate"] == pytest.approx(0.75)
    assert rep["tests"]["h1_accuracy_mcnemar"]["p_value"] < 0.05
    md = render_markdown_summary(rep)
    assert "McNemar exacta" in md and "Wilcoxon pareada" in md
