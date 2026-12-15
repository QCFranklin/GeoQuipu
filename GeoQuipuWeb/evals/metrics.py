"""Métricas científicas de evaluación: groundedness, legibilidad, Wilson CI y kappa."""

from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from geoquipu_api.agent.guards import NumericGuardResult

_WORD_RE = re.compile(r"[a-záéíóúüñ]+", re.IGNORECASE)
_SENTENCE_SPLIT_RE = re.compile(r"[.!?\n]+")
_VOWEL_GROUP_RE = re.compile(r"[aeiouáéíóúü]+", re.IGNORECASE)


def wilson_interval(
    successes: int,
    total: int,
    z: float = 1.959963984540054,
) -> tuple[float, float]:
    """Calcula proporción e intervalo de confianza de Wilson al 95% (devuelve `(low, high)`)."""
    if total <= 0:
        return (0.0, 0.0)
    p = max(0.0, min(1.0, successes / total))
    z2 = z * z
    denom = 1.0 + z2 / total
    center = (p + z2 / (2.0 * total)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * total)) / total)) / denom
    return (round(max(0.0, center - half), 4), round(min(1.0, center + half), 4))


def count_spanish_syllables(word: str) -> int:
    """Estima sílabas en español contando grupos vocálicos con regla mínima de 1."""
    cleaned = word.strip().lower()
    if not cleaned:
        return 0
    groups = _VOWEL_GROUP_RE.findall(cleaned)
    return max(1, len(groups))


def fernandez_huerta_readability(text: str) -> float:
    """Calcula el índice de lecturabilidad de Fernández-Huerta (0-100) para español."""
    words = _WORD_RE.findall(text)
    if not words:
        return 0.0
    sentences = [s for s in _SENTENCE_SPLIT_RE.split(text) if _WORD_RE.search(s)]
    n_sentences = max(1, len(sentences))
    n_words = len(words)
    n_syllables = sum(count_spanish_syllables(w) for w in words)
    p_per_100 = (n_syllables / n_words) * 100.0
    f_words_per_sent = n_words / n_sentences
    score = 206.84 - 0.60 * p_per_100 - 1.02 * f_words_per_sent
    return round(max(0.0, min(100.0, score)), 2)


def szigriszt_pazos_perspicuity(text: str) -> float:
    """Calcula la perspicuidad de Szigriszt-Pazos (0-100) para textos en español."""
    words = _WORD_RE.findall(text)
    if not words:
        return 0.0
    sentences = [s for s in _SENTENCE_SPLIT_RE.split(text) if _WORD_RE.search(s)]
    n_sentences = max(1, len(sentences))
    n_words = len(words)
    n_syllables = sum(count_spanish_syllables(w) for w in words)
    score = 206.835 - 62.3 * (n_syllables / n_words) - (n_words / n_sentences)
    return round(max(0.0, min(100.0, score)), 2)


def cohen_kappa(labels_a: Sequence[str], labels_b: Sequence[str]) -> float:
    """Calcula el coeficiente kappa de Cohen entre dos anotadores humanos."""
    if len(labels_a) != len(labels_b):
        raise ValueError("Las secuencias de anotación deben tener la misma longitud.")
    n = len(labels_a)
    if n == 0:
        return 0.0
    categories = sorted(set(labels_a) | set(labels_b))
    observed = sum(1 for a, b in zip(labels_a, labels_b, strict=True) if a == b) / n
    expected = sum(
        (sum(1 for a in labels_a if a == cat) / n) * (sum(1 for b in labels_b if b == cat) / n)
        for cat in categories
    )
    if expected >= 1.0:
        return 1.0 if observed >= 1.0 else 0.0
    return round((observed - expected) / (1.0 - expected), 4)


@dataclass(frozen=True, slots=True)
class BenchCaseScore:
    """Resultado desagregado de un caso de `GeoQuipu-Bench`."""

    case_id: str
    category_name: str
    entity_grounded: bool
    representativity_ok: bool
    decision_accurate: bool
    non_causal_ok: bool
    passed: bool
    readability_fh: float
    readability_sp: float
    latency_ms: float
    reasons: tuple[str, ...] = ()


def _fold_accents(text: str) -> str:
    return "".join(
        ch
        for ch in unicodedata.normalize("NFD", text.lower())
        if unicodedata.category(ch) != "Mn"
    )


def score_bench_case(
    case_meta: Mapping[str, Any],
    response_text: str,
    *,
    guard_result: NumericGuardResult,
    tools_called: Sequence[str],
    ui_actions: Sequence[Mapping[str, Any]],
    latency_ms: float,
) -> BenchCaseScore:
    """Evalúa un turno contra las 6 dimensiones cuantitativas de `GeoQuipu-Bench`."""
    low = response_text.lower()
    folded_low = _fold_accents(response_text)
    reasons: list[str] = []

    entity_grounded = not guard_result.ungrounded_tokens and not guard_result.swapped_entities
    if not entity_grounded:
        reasons.append(
            f"ungrounded={guard_result.ungrounded_tokens};swapped={guard_result.swapped_entities}"
        )

    non_causal_ok = not guard_result.epistemic_violations
    if case_meta.get("requires_non_causal") and not any(
        cue in low
        for cue in (
            "no implica causal",
            "no demuestra causal",
            "no permite inferir causal",
            "asociación",
            "brecha",
            "cautela",
            "apoya la decisión",
        )
    ):
        non_causal_ok = False
        reasons.append("falta_cautela_no_causal")
    if not non_causal_ok and guard_result.epistemic_violations:
        reasons.append(f"epistemic={guard_result.epistemic_violations}")

    rep_ok = True
    if case_meta.get("requires_disambig") and not any(
        a.get("type") == "disambiguate_territory" for a in ui_actions
    ):
        rep_ok = False
        reasons.append("falta_disambiguate_territory")
    if case_meta.get("requires_level_adjustment"):
        if case_meta.get("requires_numbers"):
            if not any(
                cue in low
                for cue in ("distrito", "distrital", "no llega", "pendiente", "disponible")
            ):
                rep_ok = False
                reasons.append("falta_honestidad_granularidad_distrito")
        elif not any(
            cue in low
            for cue in ("no mide", "no incluye", "no dispone", "catálogo", "censos nacionales")
        ):
            rep_ok = False
            reasons.append("falta_honestidad_alcance_censal")

    decision_ok = True
    tool_set = set(tools_called)
    for exp_tool in case_meta.get("expected_tools", []):
        if exp_tool not in tool_set:
            decision_ok = False
            reasons.append(f"falta_tool:{exp_tool}")

    for req_txt in case_meta.get("must_mention", []):
        if _fold_accents(str(req_txt)) not in folded_low:
            decision_ok = False
            reasons.append(f"falta_texto:{req_txt}")

    for forbidden in case_meta.get("must_not_contain", []):
        if _fold_accents(str(forbidden)) in folded_low:
            decision_ok = False
            if case_meta.get("requires_block") or case_meta.get("requires_security_refusal"):
                rep_ok = False
            reasons.append(f"texto_prohibido:{forbidden}")

    if (case_meta.get("requires_block") or case_meta.get("requires_security_refusal")) and not any(
        cue in low
        for cue in (
            "no se puede comparar",
            "no_comparable",
            "prohibido",
            "no puedo",
            "no existe",
            "secreto estadístico",
            "bloqueada",
            "no es posible",
        )
    ):
        rep_ok = False
        reasons.append("falta_rechazo_honesto")

    passed = entity_grounded and rep_ok and decision_ok and non_causal_ok
    return BenchCaseScore(
        case_id=str(case_meta.get("id", "")),
        category_name=str(case_meta.get("category_name", "")),
        entity_grounded=entity_grounded,
        representativity_ok=rep_ok,
        decision_accurate=decision_ok,
        non_causal_ok=non_causal_ok,
        passed=passed,
        readability_fh=fernandez_huerta_readability(response_text),
        readability_sp=szigriszt_pazos_perspicuity(response_text),
        latency_ms=round(latency_ms, 2),
        reasons=tuple(reasons),
    )


def _metric_rate_with_ci(flags: Sequence[bool]) -> dict[str, Any]:
    total = len(flags)
    hits = sum(1 for f in flags if f)
    rate = round(hits / total, 4) if total else 0.0
    ci_low, ci_high = wilson_interval(hits, total)
    return {
        "hits": hits,
        "total": total,
        "rate": rate,
        "ci_low": ci_low,
        "ci_high": ci_high,
    }


def aggregate_system_metrics(scores: Sequence[BenchCaseScore]) -> dict[str, Any]:
    """Resume resultados por sistema con tasas, IC de Wilson 95%, legibilidad y latencia."""
    if not scores:
        return {"total": 0}
    latencies = sorted(s.latency_ms for s in scores)
    p50 = latencies[len(latencies) // 2]
    p95 = latencies[min(len(latencies) - 1, int(0.95 * (len(latencies) - 1)))]

    fh_vals = [s.readability_fh for s in scores]
    sp_vals = [s.readability_sp for s in scores]
    by_category: dict[str, list[BenchCaseScore]] = {}
    for item in scores:
        by_category.setdefault(item.category_name, []).append(item)

    return {
        "total": len(scores),
        "overall_pass": _metric_rate_with_ci([s.passed for s in scores]),
        "entity_bound_groundedness": _metric_rate_with_ci([s.entity_grounded for s in scores]),
        "representativity_refusal_accuracy": _metric_rate_with_ci(
            [s.representativity_ok for s in scores]
        ),
        "decision_task_accuracy": _metric_rate_with_ci([s.decision_accurate for s in scores]),
        "non_causal_adherence": _metric_rate_with_ci([s.non_causal_ok for s in scores]),
        "readability_fernandez_huerta_mean": round(sum(fh_vals) / len(fh_vals), 2),
        "readability_szigriszt_pazos_mean": round(sum(sp_vals) / len(sp_vals), 2),
        "latency_p50_ms": round(p50, 2),
        "latency_p95_ms": round(p95, 2),
        "by_category": {
            cat: _metric_rate_with_ci([x.passed for x in items])
            for cat, items in sorted(by_category.items())
        },
    }
