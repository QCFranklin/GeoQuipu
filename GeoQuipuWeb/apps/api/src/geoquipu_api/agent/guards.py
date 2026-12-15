"""Guardia determinista de verificación numérica para respuestas de QuipuBot [ARCH-04 §4.3]."""

from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

# Detecta números con signo opcional, separadores de miles (coma o espacio) y decimales
_NUMBER_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_.:/-])([+-]?\d+(?:[.,]\d+)?(?:\s*\d{3})*)(?![A-Za-z0-9_])"
)
_COMPACT_INT_RE = re.compile(r"^\d{1,3}(?:,\d{3})+(?:\.\d+)?$")
_DOT_THOUSANDS_RE = re.compile(r"^\d{1,3}(?:\.\d{3})+$")
_LINE_LIST_MARKER_RE = re.compile(r"^\s*\d+\.(?=\s)")
_SLOT_RE = re.compile(r"\{\{([a-zA-Z0-9_.:-]+)\}\}")
_DEFAULT_ALLOWED_YEARS = frozenset({2007.0, 2017.0, 2025.0})

_CLAUSE_SPLIT_RE = re.compile(
    r"(?:(?<=[.!?\n])\s+|;\s+|,\s+(?=(?:mientras|pero|en\s+cambio)\b))",
    re.IGNORECASE,
)

_NEGATED_CAUSAL_RE = re.compile(
    r"\b(?:no\s+(?:demuestra|prueba|implica|permite\s+inferir)|sin\s+implicar)\b",
    re.IGNORECASE,
)
_CAUSAL_OVERCLAIM_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(?:esto|ello|ese\s+dato)\s+(?:demuestra|prueba|confirma)\s+que\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:causa|provoca|origina|genera)\s+(?:directamente|que\b|m[aá]s\b|menos\b|"
        r"mayor\b|menor\b|pobreza\b|desempleo\b|analfabetismo\b|informalidad\b)",
        re.IGNORECASE,
    ),
    re.compile(r"\bes\s+la\s+causa\s+(?:directa|principal)\s+de\b", re.IGNORECASE),
)
_PRESCRIPTIVE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(?:debes|deber[ií]as|tienes\s+que)\s+(?:invertir|abrir|construir|elegir)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bte\s+(?:recomiendo|aconsejo)\s+(?:invertir|abrir|elegir)\b", re.IGNORECASE),
    re.compile(
        r"\b(?:la\s+mejor\s+opci[oó]n|el\s+mejor\s+lugar)\s+para\s+(?:invertir|abrir)\b",
        re.IGNORECASE,
    ),
)


def _norm_entity_text(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.strip().lower())
    without_marks = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    cleaned = "".join(ch if (ch.isalnum() or ch.isspace()) else " " for ch in without_marks)
    return " ".join(cleaned.split())


@dataclass(slots=True)
class NumericGuardResult:
    """Resultado de auditar cifras, enlace entidad-valor y seguridad epistémica."""

    ok: bool
    extracted_numbers: list[float] = field(default_factory=list)
    ungrounded_tokens: list[str] = field(default_factory=list)
    swapped_entities: list[str] = field(default_factory=list)
    epistemic_violations: list[str] = field(default_factory=list)
    reason: str | None = None


def collect_numbers_and_ids(
    payload: Any,
    *,
    numbers: set[float] | None = None,
    identifiers: set[str] | None = None,
) -> tuple[set[float], set[str]]:
    """Extrae recursivamente todos los valores numéricos e IDs territoriales de un dict/modelo."""
    out_nums = numbers if numbers is not None else set()
    out_ids = identifiers if identifiers is not None else set()

    if payload is None or isinstance(payload, bool):
        return out_nums, out_ids
    if isinstance(payload, int | float):
        if math.isfinite(float(payload)):
            val = float(payload)
            out_nums.add(val)
            # Incluye equivalente porcentual para proporciones/tasas en (-1, 1]
            if -1.0 <= val <= 1.0 and val != 0.0:
                out_nums.add(val * 100.0)
        return out_nums, out_ids
    if isinstance(payload, str):
        stripped = payload.strip()
        if stripped.isdigit() and len(stripped) in {2, 4, 6}:
            out_ids.add(stripped)
            out_nums.add(float(int(stripped)))
        if ":" in stripped:
            prefix, _, code = stripped.partition(":")
            if prefix in {"dpto", "prov", "dist", "harm", "ccpp", "mz", "com"} and code.isdigit():
                out_ids.add(code)
                out_ids.add(stripped)
                out_nums.add(float(int(code)))
        return out_nums, out_ids
    if isinstance(payload, dict):
        for v in payload.values():
            collect_numbers_and_ids(v, numbers=out_nums, identifiers=out_ids)
        return out_nums, out_ids
    if isinstance(payload, Iterable):
        for item in payload:
            collect_numbers_and_ids(item, numbers=out_nums, identifiers=out_ids)
        return out_nums, out_ids
    if hasattr(payload, "model_dump"):
        collect_numbers_and_ids(
            payload.model_dump(mode="json"),
            numbers=out_nums,
            identifiers=out_ids,
        )
    return out_nums, out_ids


def _parse_numeric_token(raw: str) -> float | None:
    token = raw.strip().replace(" ", "")
    if not token:
        return None
    if _COMPACT_INT_RE.match(token):
        token = token.replace(",", "")
    elif _DOT_THOUSANDS_RE.match(token):
        token = token.replace(".", "")
    elif "," in token and "." not in token:
        # Convención coma decimal o separador de miles en español
        parts = token.split(",")
        if len(parts) == 2 and len(parts[1]) == 3 and len(parts[0].lstrip("+-")) >= 1:
            token = parts[0] + parts[1]
        else:
            token = token.replace(",", ".")
    try:
        val = float(token)
        return val if math.isfinite(val) else None
    except ValueError:
        return None


def _matches_allowed_number(
    value: float,
    allowed_numbers: set[float],
    *,
    raw_token: str,
) -> bool:
    if value in allowed_numbers:
        return True

    decimals = 0
    norm_tok = raw_token.replace(",", ".").strip()
    if "." in norm_tok and not _DOT_THOUSANDS_RE.match(raw_token.strip()):
        decimals = len(norm_tok.split(".", 1)[1])
    abs_step = (10.0 ** (-decimals)) * 0.55

    for ref in allowed_numbers:
        if abs(value - ref) <= max(1e-6, abs(ref) * 1e-5):
            return True
        if round(ref, decimals) == round(value, decimals) and abs(value - ref) <= abs_step:
            return True
    return False


def _extract_tokens_with_context(text: str) -> list[tuple[str, bool]]:
    results: list[tuple[str, bool]] = []
    for line in text.splitlines():
        list_marker_span: tuple[int, int] | None = None
        m_list = _LINE_LIST_MARKER_RE.match(line)
        if m_list:
            list_marker_span = m_list.span()
        for match in _NUMBER_TOKEN_RE.finditer(line):
            is_list_marker = bool(
                list_marker_span
                and match.start() >= list_marker_span[0]
                and match.end() <= list_marker_span[1]
            )
            results.append((match.group(1), is_list_marker))
    return results


def verify_response_numbers(
    text: str,
    *,
    allowed_numbers: set[float],
    allowed_identifiers: set[str] | None = None,
    user_prompt: str = "",
    allowed_years: set[float] | None = None,
) -> NumericGuardResult:
    """Verifica que los números citados estén respaldados por herramientas o la consulta."""
    prompt_nums: set[float] = set()
    for raw_tok, _ in _extract_tokens_with_context(user_prompt):
        parsed = _parse_numeric_token(raw_tok)
        if parsed is not None:
            prompt_nums.add(parsed)

    years_pool = set(allowed_years) if allowed_years is not None else set(_DEFAULT_ALLOWED_YEARS)
    combined_allowed = set(allowed_numbers) | prompt_nums | years_pool
    id_set = allowed_identifiers or set()

    extracted: list[float] = []
    ungrounded: list[str] = []

    for raw_tok, is_list_marker in _extract_tokens_with_context(text):
        if is_list_marker:
            continue
        cleaned_raw = raw_tok.strip().lstrip("+-")
        if cleaned_raw in id_set:
            continue
        parsed = _parse_numeric_token(raw_tok)
        if parsed is None:
            continue
        extracted.append(parsed)
        if not _matches_allowed_number(parsed, combined_allowed, raw_token=raw_tok):
            ungrounded.append(raw_tok.strip())

    if ungrounded:
        return NumericGuardResult(
            ok=False,
            extracted_numbers=extracted,
            ungrounded_tokens=ungrounded,
            reason=(
                "La respuesta contiene valores numéricos sin respaldo directo de herramientas "
                f"en el turno actual: {', '.join(ungrounded)}."
            ),
        )
    return NumericGuardResult(ok=True, extracted_numbers=extracted, ungrounded_tokens=[])


def verify_entity_number_binding(
    text: str,
    *,
    entity_values: Mapping[str, set[float]],
    summary_numbers: set[float] | None = None,
    allowed_identifiers: set[str] | None = None,
    user_prompt: str = "",
    allowed_years: set[float] | None = None,
) -> list[str]:
    """Detecta cruces de cifras entre territorios consultados en el mismo turno."""
    if len(entity_values) < 2:
        return []

    norm_entities: dict[str, set[float]] = {
        _norm_entity_text(name): vals
        for name, vals in entity_values.items()
        if _norm_entity_text(name) and vals
    }
    if len(norm_entities) < 2:
        return []

    prompt_nums: set[float] = set()
    for raw_tok, _ in _extract_tokens_with_context(user_prompt):
        parsed = _parse_numeric_token(raw_tok)
        if parsed is not None:
            prompt_nums.add(parsed)

    shared_allowed = set(summary_numbers or ()) | prompt_nums | (
        set(allowed_years) if allowed_years is not None else set(_DEFAULT_ALLOWED_YEARS)
    )
    id_set = allowed_identifiers or set()
    mismatches: list[str] = []

    for clause in _CLAUSE_SPLIT_RE.split(text):
        norm_sent = f" {_norm_entity_text(clause)} "
        mentioned = [
            ent for ent in norm_entities if f" {ent} " in norm_sent
        ]
        if len(mentioned) != 1:
            continue
        target_ent = mentioned[0]
        target_nums = norm_entities[target_ent]
        other_nums: set[float] = set()
        for other_ent, other_vals in norm_entities.items():
            if other_ent != target_ent:
                other_nums.update(other_vals)

        for raw_tok, is_list_marker in _extract_tokens_with_context(clause):
            if is_list_marker:
                continue
            cleaned_raw = raw_tok.strip().lstrip("+-")
            if cleaned_raw in id_set:
                continue
            parsed = _parse_numeric_token(raw_tok)
            if parsed is None:
                continue
            if _matches_allowed_number(parsed, shared_allowed, raw_token=raw_tok):
                continue
            if _matches_allowed_number(parsed, target_nums, raw_token=raw_tok):
                continue
            if _matches_allowed_number(parsed, other_nums, raw_token=raw_tok):
                mismatches.append(f"{target_ent}:{raw_tok.strip()}")

    return mismatches


def verify_epistemic_safety(text: str) -> list[str]:
    """Detecta afirmaciones causales sin sustento o prescripciones categóricas al usuario."""
    violations: list[str] = []
    for sentence in re.split(r"(?<=[.!?\n])\s+", text):
        if not sentence.strip():
            continue
        if _NEGATED_CAUSAL_RE.search(sentence) is None:
            for pat in _CAUSAL_OVERCLAIM_PATTERNS:
                m = pat.search(sentence)
                if m:
                    violations.append(f"afirmación_causal:{m.group(0)}")
                    break
        for pat in _PRESCRIPTIVE_PATTERNS:
            m = pat.search(sentence)
            if m:
                violations.append(f"prescripción:{m.group(0)}")
                break
    return violations


def audit_quipubot_response(
    text: str,
    *,
    allowed_numbers: set[float],
    allowed_identifiers: set[str] | None = None,
    user_prompt: str = "",
    allowed_years: set[float] | None = None,
    entity_values: Mapping[str, set[float]] | None = None,
    summary_numbers: set[float] | None = None,
) -> NumericGuardResult:
    """Auditoría integral: cifras, año consultado, entidad-cifra y seguridad epistémica."""
    num_res = verify_response_numbers(
        text,
        allowed_numbers=allowed_numbers,
        allowed_identifiers=allowed_identifiers,
        user_prompt=user_prompt,
        allowed_years=allowed_years,
    )
    swapped = (
        verify_entity_number_binding(
            text,
            entity_values=entity_values,
            summary_numbers=summary_numbers,
            allowed_identifiers=allowed_identifiers,
            user_prompt=user_prompt,
            allowed_years=allowed_years,
        )
        if entity_values
        else []
    )
    epistemic = verify_epistemic_safety(text)

    if num_res.ok and not swapped and not epistemic:
        return num_res

    reasons: list[str] = []
    if num_res.reason:
        reasons.append(num_res.reason)
    if swapped:
        reasons.append(
            "Posible intercambio de cifras entre territorios ("
            + ", ".join(swapped)
            + "). Verifica qué valor pertenece exactamente a cada lugar."
        )
    if epistemic:
        reasons.append(
            "Evita afirmaciones causales o prescripciones categóricas ("
            + ", ".join(epistemic)
            + "); describe los datos y sus cautelas."
        )
    return NumericGuardResult(
        ok=False,
        extracted_numbers=num_res.extracted_numbers,
        ungrounded_tokens=num_res.ungrounded_tokens,
        swapped_entities=swapped,
        epistemic_violations=epistemic,
        reason=" ".join(reasons),
    )


def resolve_template_slots(template: str, slots: Mapping[str, str]) -> str:
    """Sustituye marcadores `{{clave}}` determinísticamente verificando cobertura exacta."""

    def _replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in slots:
            raise ValueError(f"Slot no respaldado en plantilla verificable: `{key}`.")
        return slots[key]

    return _SLOT_RE.sub(_replace, template)
