"""Genera tablas reproducibles de validación INEI, benchmark y caso de estudio del artículo."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import polars as pl

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR / "apps" / "api" / "src") not in sys.path:
    sys.path.insert(0, str(ROOT_DIR / "apps" / "api" / "src"))
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from evals.baselines import run_baselines_suite  # noqa: E402

from geoquipu_stats_classic import wilson_proportion_ci  # noqa: E402


def compute_inei_reconciliation(release_id: str = "dr-dev-r0") -> dict[str, Any]:
    """Verifica totales nacionales del release, crosswalk 2017->2025 y oráculo Wilson."""
    rel_dir = ROOT_DIR / "data" / "release" / release_id
    totals: list[dict[str, Any]] = []
    for ds_id in ("censo_2017", "censo_2025"):
        p_path = rel_dir / ds_id / "agg" / "agregados_pais.parquet"
        if not p_path.is_file():
            continue
        row = pl.read_parquet(p_path).to_dicts()[0]
        totals.append(
            {
                "dataset_id": ds_id,
                "geo_id": str(row["geo_id"]),
                "pob_censada": int(row["pob_censada"]),
                "hogares": int(row["hogares"]),
                "viviendas_empadronadas": int(row["viviendas_empadronadas"]),
                "source_mode": str(row["source_mode"]),
            }
        )

    cw_path = rel_dir / "harmonization" / "ubigeo_crosswalk.parquet"
    cw_rows = pl.read_parquet(cw_path).height if cw_path.is_file() else 0

    golden_path = ROOT_DIR / "tests" / "golden" / "wilson_golden.json"
    golden = json.loads(golden_path.read_text(encoding="utf-8"))
    max_abs_err = 0.0
    for exp in golden:
        est, lo, hi = wilson_proportion_ci(exp["num"], exp["den"], confidence=0.95)
        max_abs_err = max(
            max_abs_err,
            abs(est - float(exp["estimate"])),
            abs(lo - float(exp["ci_low"])),
            abs(hi - float(exp["ci_high"])),
        )

    return {
        "release_id": release_id,
        "census_national_totals": totals,
        "crosswalk_rows": cw_rows,
        "wilson_golden_max_abs_err": max_abs_err,
        "census_reconciliation_pass": len(totals) == 2 and cw_rows > 0 and max_abs_err < 1e-6,
    }


def compute_intercensal_case_study(release_id: str = "dr-dev-r0") -> dict[str, Any]:
    """Calcula variaciones nacionales/departamentales 2017->2025 sobre `metric_agregados`."""
    rel_dir = ROOT_DIR / "data" / "release" / release_id
    m17_path = rel_dir / "censo_2017" / "agg" / "metric_agregados.parquet"
    m25_path = rel_dir / "censo_2025" / "agg" / "metric_agregados.parquet"
    if not m17_path.is_file() or not m25_path.is_file():
        return {"available": False, "rows": []}

    focus_metrics = (
        "viv_agua_red_publica",
        "viv_electricidad_red_publica",
        "hog_internet",
        "pob_analfabetismo_15mas",
    )
    df17 = (
        pl.read_parquet(m17_path)
        .filter((pl.col("geo_level") == "pais") & (pl.col("metric_id").is_in(list(focus_metrics))))
        .select(["metric_id", "num", "den"])
    )
    df25 = (
        pl.read_parquet(m25_path)
        .filter((pl.col("geo_level") == "pais") & (pl.col("metric_id").is_in(list(focus_metrics))))
        .select(["metric_id", "num", "den"])
    )
    map17 = {r["metric_id"]: r for r in df17.to_dicts()}
    map25 = {r["metric_id"]: r for r in df25.to_dicts()}

    rows: list[dict[str, Any]] = []
    for m_id in focus_metrics:
        r17 = map17.get(m_id)
        r25 = map25.get(m_id)
        if not r17 or not r25 or r17["den"] <= 0 or r25["den"] <= 0:
            continue
        p17 = round((float(r17["num"]) / float(r17["den"])) * 100.0, 2)
        p25 = round((float(r25["num"]) / float(r25["den"])) * 100.0, 2)
        rows.append(
            {
                "metric_id": m_id,
                "pct_2017": p17,
                "pct_2025": p25,
                "delta_pp": round(p25 - p17, 2),
                "den_2017": int(r17["den"]),
                "den_2025": int(r25["den"]),
            }
        )
    return {"available": True, "release_id": release_id, "national_indicators": rows}


def _pct_ci_str(rate_obj: dict[str, Any]) -> str:
    pct = rate_obj["rate"] * 100.0
    lo = rate_obj["ci_low"] * 100.0
    hi = rate_obj["ci_high"] * 100.0
    return f"{pct:.1f}% [{lo:.1f}, {hi:.1f}]"


def render_markdown_report(payload: dict[str, Any]) -> str:
    """Formatea tablas listas para inspección y manuscrito en Markdown."""
    recon = payload["inei_reconciliation"]
    bench = payload["geoquipu_bench"]
    study = payload["intercensal_case_study"]

    lines: list[str] = [
        "# GeoQuipu — Reporte Reproducible del Artículo",
        "",
        f"- **Generado (UTC):** `{payload['generated_at']}`",
        f"- **Release:** `{recon['release_id']}`",
        f"- **GeoQuipu-Bench:** `{bench['total_cases']}` casos · κ de Cohen inter-anotador = "
        f"`{bench['inter_annotator_cohen_kappa']:.4f}`",
        "",
        "## 1. Cuadre Censal INEI, Crosswalk 2017↔2025 y Oráculo Wilson (R `binom`/`PropCIs`)",
        "",
        "| Operativo | Población censada | Hogares | Viviendas | Modo origen |",
        "| :--- | ---: | ---: | ---: | :--- |",
    ]
    for item in recon["census_national_totals"]:
        lines.append(
            f"| `{item['dataset_id']}` | {item['pob_censada']:,} | {item['hogares']:,} | "
            f"{item['viviendas_empadronadas']:,} | `{item['source_mode']}` |"
        )
    lines.extend(
        [
            "",
            f"- Filas en `ubigeo_crosswalk.parquet` (2017↔2025): `{recon['crosswalk_rows']:,}`",
            "- Error absoluto máximo vs. oráculo R Wilson (proporción e IC 95%): "
            f"`{recon['wilson_golden_max_abs_err']:.2e}`",
            "",
            "## 2. Comparativa de Baselines y Ablaciones (`GeoQuipu-Bench`, IC Wilson 95%)",
            "",
            "| Sistema | Overall | Entity-Grounded | Rep./Refusal | Decision Acc. | "
            "Non-Causal | Legib. FH | p50 (ms) |",
            "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | ---: |",
        ]
    )
    for sys_item in bench["systems"]:
        m = sys_item["metrics"]
        lines.append(
            f"| {sys_item['label']} | {_pct_ci_str(m['overall_pass'])} | "
            f"{_pct_ci_str(m['entity_bound_groundedness'])} | "
            f"{_pct_ci_str(m['representativity_refusal_accuracy'])} | "
            f"{_pct_ci_str(m['decision_task_accuracy'])} | "
            f"{_pct_ci_str(m['non_causal_adherence'])} | "
            f"{m['readability_fernandez_huerta_mean']:.1f} | "
            f"{m['latency_p50_ms']:.2f} |"
        )

    lines.extend(
        [
            "",
            "## 3. Caso de Estudio Intercensal Nacional (2017 ↔ 2025)",
            "",
            "| Métrica | 2017 (%) | 2025 (%) | Δ p.p. | Denominador 2025 |",
            "| :--- | ---: | ---: | ---: | ---: |",
        ]
    )
    for row in study.get("national_indicators", []):
        sign = "+" if row["delta_pp"] > 0 else ""
        lines.append(
            f"| `{row['metric_id']}` | {row['pct_2017']:.2f}% | {row['pct_2025']:.2f}% | "
            f"{sign}{row['delta_pp']:.2f} | {row['den_2025']:,} |"
        )
    lines.append("")
    return "\n".join(lines)


def generate_paper_artifacts(
    *,
    output_dir: Path,
    max_cases: int | None = None,
    live_models: list[str] | None = None,
    runs: int = 1,
) -> dict[str, Any]:
    """Ejecuta validación completa y escribe `paper_metrics.json` + `paper_tables.md`."""
    output_dir.mkdir(parents=True, exist_ok=True)
    recon = compute_inei_reconciliation()
    bench = asyncio.run(
        run_baselines_suite(max_cases=max_cases, live_models=live_models, runs=runs)
    )
    study = compute_intercensal_case_study()
    payload: dict[str, Any] = {
        "generated_at": datetime.now(UTC).isoformat(),
        "inei_reconciliation": recon,
        "geoquipu_bench": bench,
        "intercensal_case_study": study,
    }
    (output_dir / "paper_metrics.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (output_dir / "paper_tables.md").write_text(
        render_markdown_report(payload),
        encoding="utf-8",
    )
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Reproducibilidad científica de GeoQuipu")
    parser.add_argument(
        "--output-dir",
        default=str(ROOT_DIR / "evals" / "reports" / "latest"),
        help="Directorio de salida para JSON y tablas Markdown",
    )
    parser.add_argument("--max-cases", type=int, default=0, help="Límite opcional de casos")
    parser.add_argument("--models", default="", help="Modelos LLM separados por coma (opcional)")
    parser.add_argument("--runs", type=int, default=1, help="Corridas por modelo")
    args = parser.parse_args()

    live_models = [m.strip() for m in args.models.split(",") if m.strip()] or None
    payload = generate_paper_artifacts(
        output_dir=Path(args.output_dir),
        max_cases=args.max_cases or None,
        live_models=live_models,
        runs=args.runs,
    )
    print(f"Artefactos generados en {args.output_dir}")
    print(
        f"Kappa={payload['geoquipu_bench']['inter_annotator_cohen_kappa']:.4f}, "
        f"Sistemas={len(payload['geoquipu_bench']['systems'])}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
