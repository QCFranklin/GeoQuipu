"""Análisis estadístico reproducible del estudio con usuarios (VER-03)."""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any

from scipy import stats

ROOT_DIR = Path(__file__).resolve().parents[1]
COND_A = "GeoQuipu"
COND_B = "INEI_Tradicional"


def _wilson_ci(successes: int, total: int, z: float = 1.959963984540054) -> tuple[float, float]:
    """Intervalo de confianza de Wilson al 95 % para una proporción."""
    if total <= 0:
        return (0.0, 0.0)
    p = successes / total
    denom = 1.0 + (z * z) / total
    center = (p + (z * z) / (2.0 * total)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * total)) / total)) / denom
    return (max(0.0, center - half), min(1.0, center + half))


def _cohen_kappa_binary(r1: list[int], r2: list[int]) -> float:
    """Calcula el coeficiente κ de Cohen entre dos evaluadores binarios."""
    n = len(r1)
    if n == 0 or n != len(r2):
        return 0.0
    agree = sum(1 for a, b in zip(r1, r2, strict=True) if a == b)
    po = agree / n
    p1_yes = sum(r1) / n
    p2_yes = sum(r2) / n
    pe = p1_yes * p2_yes + (1.0 - p1_yes) * (1.0 - p2_yes)
    if abs(1.0 - pe) < 1e-12:
        return 1.0 if po >= 1.0 - 1e-12 else 0.0
    return (po - pe) / (1.0 - pe)


def _mean_ci95(values: list[float]) -> tuple[float, float, float]:
    """Retorna media e intervalo aproximado t de Student al 95 %."""
    if not values:
        return (0.0, 0.0, 0.0)
    n = len(values)
    mean_v = sum(values) / n
    if n < 2:
        return (mean_v, mean_v, mean_v)
    sd = math.sqrt(sum((x - mean_v) ** 2 for x in values) / (n - 1))
    se = sd / math.sqrt(n)
    t_crit = float(stats.t.ppf(0.975, df=n - 1))
    return (mean_v, mean_v - t_crit * se, mean_v + t_crit * se)


def _median_iqr(values: list[float]) -> tuple[float, float, float]:
    """Retorna mediana, Q1 y Q3."""
    if not values:
        return (0.0, 0.0, 0.0)
    s = sorted(values)
    n = len(s)

    def _pct(q: float) -> float:
        pos = q * (n - 1)
        lo = math.floor(pos)
        hi = math.ceil(pos)
        if lo == hi:
            return s[lo]
        return s[lo] + (pos - lo) * (s[hi] - s[lo])

    return (_pct(0.5), _pct(0.25), _pct(0.75))


def _mcnemar_exact(b_only_a: int, c_only_b: int) -> dict[str, Any]:
    """Prueba binomial exacta de McNemar para pares discordantes (b vs c)."""
    n_disc = b_only_a + c_only_b
    if n_disc == 0:
        return {"discordant_a_only": 0, "discordant_b_only": 0, "p_value": 1.0}
    res = stats.binomtest(min(b_only_a, c_only_b), n_disc, p=0.5, alternative="two-sided")
    return {
        "discordant_a_only": b_only_a,
        "discordant_b_only": c_only_b,
        "p_value": float(res.pvalue),
    }


def _wilcoxon_paired(a_vals: list[float], b_vals: list[float]) -> dict[str, Any]:
    """Prueba de rangos con signo de Wilcoxon pareada (maneja diferencias nulas)."""
    diffs = [a - b for a, b in zip(a_vals, b_vals, strict=True) if abs(a - b) > 1e-12]
    if not diffs:
        return {"n_nonzero": 0, "statistic": 0.0, "p_value": 1.0}
    res = stats.wilcoxon(diffs, alternative="two-sided", method="auto")
    return {
        "n_nonzero": len(diffs),
        "statistic": float(res.statistic),
        "p_value": float(res.pvalue),
    }


def _has_critical_error(raw: str) -> bool:
    txt = (raw or "").strip().upper()
    return bool(txt and txt != "NONE")


def load_study_rows(csv_path: Path) -> list[dict[str, str]]:
    """Lee las filas válidas y completas de desempeño desde el CSV del estudio."""
    rows: list[dict[str, str]] = []
    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            if (row.get("consensus_score") or "").strip() == "":
                continue
            rows.append(row)
    return rows


def analyze_user_study(rows: list[dict[str, str]]) -> dict[str, Any]:
    """Calcula métricas agregadas, concordancia κ y pruebas pareadas H1-H3."""
    if not rows:
        return {
            "n_participants": 0,
            "n_task_observations": 0,
            "status": "sin_observaciones_completas",
        }

    r1_list: list[int] = []
    r2_list: list[int] = []
    by_cond: dict[str, list[dict[str, str]]] = {COND_A: [], COND_B: []}
    by_part: dict[str, dict[str, list[dict[str, str]]]] = defaultdict(
        lambda: {COND_A: [], COND_B: []}
    )

    for row in rows:
        cond = row["condition"].strip()
        if cond not in by_cond:
            continue
        by_cond[cond].append(row)
        by_part[row["participant_id"].strip()][cond].append(row)
        if row.get("rater1_score", "").strip() and row.get("rater2_score", "").strip():
            r1_list.append(int(float(row["rater1_score"])))
            r2_list.append(int(float(row["rater2_score"])))

    summary_by_cond: dict[str, Any] = {}
    for cond, items in by_cond.items():
        n = len(items)
        correct = sum(int(float(it["consensus_score"])) for it in items)
        crit = sum(1 for it in items if _has_critical_error(it.get("critical_error_codes", "")))
        acc_lo, acc_hi = _wilson_ci(correct, n)
        err_lo, err_hi = _wilson_ci(crit, n)
        times = [float(it["time_sec"]) for it in items if it.get("time_sec", "").strip()]
        t_med, t_q1, t_q3 = _median_iqr(times)

        confs = [
            float(it["confidence_1_5"]) for it in items if it.get("confidence_1_5", "").strip()
        ]
        overconf = [
            ((float(it["confidence_1_5"]) - 1.0) / 4.0) - float(it["consensus_score"])
            for it in items
            if it.get("confidence_1_5", "").strip()
        ]
        sus_part = [
            float(p_items[0]["sus_score"])
            for p_items in (by_part[pid][cond] for pid in by_part)
            if p_items and p_items[0].get("sus_score", "").strip()
        ]
        tlx_part = [
            float(p_items[0]["nasa_tlx_mean"])
            for p_items in (by_part[pid][cond] for pid in by_part)
            if p_items and p_items[0].get("nasa_tlx_mean", "").strip()
        ]
        sus_mean, sus_lo, sus_hi = _mean_ci95(sus_part)
        tlx_mean, tlx_lo, tlx_hi = _mean_ci95(tlx_part)
        summary_by_cond[cond] = {
            "n_tasks": n,
            "accuracy": round(correct / max(1, n), 4),
            "accuracy_ci95": [round(acc_lo, 4), round(acc_hi, 4)],
            "critical_error_rate": round(crit / max(1, n), 4),
            "critical_error_ci95": [round(err_lo, 4), round(err_hi, 4)],
            "time_median_sec": round(t_med, 1),
            "time_iqr_sec": [round(t_q1, 1), round(t_q3, 1)],
            "confidence_mean": round(sum(confs) / max(1, len(confs)), 2),
            "overconfidence_gap": round(sum(overconf) / max(1, len(overconf)), 3),
            "sus_mean": round(sus_mean, 1),
            "sus_ci95": [round(sus_lo, 1), round(sus_hi, 1)],
            "nasa_tlx_mean": round(tlx_mean, 1),
            "nasa_tlx_ci95": [round(tlx_lo, 1), round(tlx_hi, 1)],
        }

    paired_ids = sorted(
        pid for pid, buckets in by_part.items() if buckets[COND_A] and buckets[COND_B]
    )
    acc_b_only_a = 0
    acc_c_only_b = 0
    err_b_only_a = 0
    err_c_only_b = 0
    a_times: list[float] = []
    b_times: list[float] = []
    a_sus: list[float] = []
    b_sus: list[float] = []
    a_tlx: list[float] = []
    b_tlx: list[float] = []

    for pid in paired_ids:
        pa = by_part[pid][COND_A]
        pb = by_part[pid][COND_B]
        a_all_ok = all(int(float(x["consensus_score"])) == 1 for x in pa)
        b_all_ok = all(int(float(x["consensus_score"])) == 1 for x in pb)
        if a_all_ok and not b_all_ok:
            acc_b_only_a += 1
        elif b_all_ok and not a_all_ok:
            acc_c_only_b += 1

        a_any_err = any(_has_critical_error(x.get("critical_error_codes", "")) for x in pa)
        b_any_err = any(_has_critical_error(x.get("critical_error_codes", "")) for x in pb)
        if a_any_err and not b_any_err:
            err_b_only_a += 1
        elif b_any_err and not a_any_err:
            err_c_only_b += 1

        a_t = [float(x["time_sec"]) for x in pa if x.get("time_sec", "").strip()]
        b_t = [float(x["time_sec"]) for x in pb if x.get("time_sec", "").strip()]
        if a_t and b_t:
            a_times.append(sum(a_t) / len(a_t))
            b_times.append(sum(b_t) / len(b_t))
        if pa[0].get("sus_score", "").strip() and pb[0].get("sus_score", "").strip():
            a_sus.append(float(pa[0]["sus_score"]))
            b_sus.append(float(pb[0]["sus_score"]))
        if pa[0].get("nasa_tlx_mean", "").strip() and pb[0].get("nasa_tlx_mean", "").strip():
            a_tlx.append(float(pa[0]["nasa_tlx_mean"]))
            b_tlx.append(float(pb[0]["nasa_tlx_mean"]))

    return {
        "status": "ok",
        "n_participants": len(by_part),
        "n_paired_participants": len(paired_ids),
        "n_task_observations": len(rows),
        "inter_rater_cohen_kappa": round(_cohen_kappa_binary(r1_list, r2_list), 4),
        "conditions": summary_by_cond,
        "tests": {
            "h1_accuracy_mcnemar": _mcnemar_exact(acc_b_only_a, acc_c_only_b),
            "h2_critical_errors_mcnemar": _mcnemar_exact(err_b_only_a, err_c_only_b),
            "h3_time_wilcoxon": _wilcoxon_paired(a_times, b_times),
            "h3_sus_wilcoxon": _wilcoxon_paired(a_sus, b_sus),
            "h3_nasa_tlx_wilcoxon": _wilcoxon_paired(a_tlx, b_tlx),
        },
    }


def render_markdown_summary(report: dict[str, Any]) -> str:
    """Genera tabla Markdown lista para manuscrito a partir del reporte estadístico."""
    if report.get("status") != "ok":
        return (
            "# Estudio con Usuarios (VER-03)\n\n"
            "Sin observaciones completas calificadas aún en la plantilla.\n"
        )
    ca = report["conditions"][COND_A]
    cb = report["conditions"][COND_B]
    tests = report["tests"]
    lines = [
        "# Resultados del Estudio Empírico con Usuarios No Expertos (VER-03)",
        "",
        f"- **Participantes pareados:** `N = {report['n_paired_participants']}` "
        f"({report['n_task_observations']} tareas calificadas)",
        f"- **Concordancia inter-evaluador (κ):** `{report['inter_rater_cohen_kappa']:.3f}`",
        "",
        "| Métrica | GeoQuipu | INEI Tradicional | Prueba estadística | p-valor |",
        "| :--- | :---: | :---: | :--- | ---: |",
        f"| Exactitud objetiva | {ca['accuracy'] * 100:.1f}% | {cb['accuracy'] * 100:.1f}% "
        f"| McNemar exacta | `{tests['h1_accuracy_mcnemar']['p_value']:.4f}` |",
        f"| Tasa de errores críticos | {ca['critical_error_rate'] * 100:.1f}% | "
        f"{cb['critical_error_rate'] * 100:.1f}% | McNemar exacta | "
        f"`{tests['h2_critical_errors_mcnemar']['p_value']:.4f}` |",
        f"| Tiempo mediano (seg) | {ca['time_median_sec']:.1f} | {cb['time_median_sec']:.1f} "
        f"| Wilcoxon pareada | `{tests['h3_time_wilcoxon']['p_value']:.4f}` |",
        f"| Usabilidad SUS (0-100) | {ca['sus_mean']:.1f} | {cb['sus_mean']:.1f} "
        f"| Wilcoxon pareada | `{tests['h3_sus_wilcoxon']['p_value']:.4f}` |",
        f"| Carga NASA-TLX (0-100) | {ca['nasa_tlx_mean']:.1f} | {cb['nasa_tlx_mean']:.1f} "
        f"| Wilcoxon pareada | `{tests['h3_nasa_tlx_wilcoxon']['p_value']:.4f}` |",
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Análisis pareado del estudio con usuarios")
    parser.add_argument(
        "--input",
        type=Path,
        default=ROOT_DIR.parent
        / "SDD"
        / "05_verificacion"
        / "estudio_usuarios"
        / "05_registro_resultados_plantilla.csv",
    )
    parser.add_argument("--output-json", type=Path, default=None)
    parser.add_argument("--output-md", type=Path, default=None)
    args = parser.parse_args()

    rows = load_study_rows(args.input)
    report = analyze_user_study(rows)
    if args.output_json:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        args.output_json.write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    if args.output_md:
        args.output_md.parent.mkdir(parents=True, exist_ok=True)
        args.output_md.write_text(render_markdown_summary(report), encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
