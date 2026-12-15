"""Herramientas de consulta de métricas certificadas y comparación intercensal [SPEC-03 §5]."""

from __future__ import annotations

from typing import Any, Literal

from pydantic_ai import RunContext

from geoquipu_api.agent.tools.context import (
    QuipuBotDeps,
    build_chart_row_meta,
    build_scope_payload,
    error_envelope,
    inherit_turn_scope,
    select_focused_and_ranked_rows,
)
from geoquipu_api.services import (
    compare_intercensal as svc_compare_intercensal,
)
from geoquipu_api.services import (
    query_indicator as svc_query_indicator,
)
from geoquipu_api.services.contracts import (
    IndicatorQueryRequest,
    IntercensalQueryRequest,
)
from geoquipu_api.services.plain_caveats import (
    format_plain_metric_value,
    translate_quality_flags,
)
from geoquipu_core import (
    ComparabilityLevel,
    GeoLevel,
    GeoQuipuError,
    HarmonizationMode,
    QualityFlag,
)


def _record_scope_entities_and_years(
    deps: QuipuBotDeps,
    *,
    datasets: list[str],
    summary: dict[str, Any],
    row_groups: list[list[dict[str, Any]]],
) -> None:
    """Registra años de operativos, resumen y valores por entidad para auditoría."""
    for ds in datasets:
        deps.record_dataset_year(ds)
    deps.record_summary_data(summary)
    for group in row_groups:
        for row in group:
            deps.record_entity_values(row.get("nombre"), row)
            deps.record_entity_values(row.get("geo_id"), row)


def _extract_row_quality_flags(rows: list[dict[str, Any]]) -> list[QualityFlag]:
    """Extrae banderas de calidad tipadas desde filas serializadas."""
    out: list[QualityFlag] = []
    for row in rows:
        for raw in row.get("quality_flags") or []:
            try:
                flag = QualityFlag(str(raw))
            except ValueError:
                continue
            if flag not in out:
                out.append(flag)
    return out


def _push_query_decision_card(
    deps: QuipuBotDeps,
    *,
    source_tool: str,
    dataset_id: str,
    metric_id: str,
    metric_label: str,
    unit: str,
    dataset_kind: str,
    focus_row: dict[str, Any] | None,
    summary: dict[str, Any],
    warnings: list[str],
    level_adjusted: bool = False,
    comparability: ComparabilityLevel | None = None,
    value_key: str = "display_value",
    followups: list[str] | None = None,
) -> None:
    """Construye y encola una tarjeta ciudadana `decision_card` determinista."""
    metric_meta = deps.container.catalog.metrics.get(metric_id)
    meaning_plain = ""
    if metric_meta is not None:
        meaning_plain = metric_meta.plain_explanation or metric_meta.descripcion

    if focus_row is not None and isinstance(focus_row.get(value_key), int | float):
        target_label = str(focus_row.get("nombre") or focus_row.get("geo_id") or "")
        val_txt = format_plain_metric_value(float(focus_row[value_key]), unit)
        headline = f"{metric_label} en {target_label}: {val_txt}"
        target_geo_id = str(focus_row.get("geo_id") or "") or None
        flags = _extract_row_quality_flags([focus_row])
    else:
        mean_raw = summary.get("mean")
        mean_txt = format_plain_metric_value(
            float(mean_raw) if isinstance(mean_raw, int | float) else None,
            unit,
        )
        headline = f"{metric_label} ({dataset_id}): promedio {mean_txt}"
        target_geo_id = None
        flags = []

    trust = translate_quality_flags(
        flags,
        dataset_kind=dataset_kind,
        level_adjusted=level_adjusted,
        comparability=comparability,
        extra_warnings=warnings[:2],
    )
    deps.push_decision_card(
        {
            "headline": headline,
            "meaning_plain": meaning_plain,
            "trust_level": trust.trust_level,
            "badge_label": trust.badge_label,
            "caveats": trust.plain_warnings,
            "followups": followups
            or [
                "Comparar con su provincia y departamento",
                "Ver zonas prioritarias del mismo ámbito",
            ],
            "source_tool": source_tool,
            "dataset_id": dataset_id,
            "metric_id": metric_id,
            "focus_geo_id": target_geo_id,
        }
    )


async def tool_query_certified_metric(
    ctx: RunContext[QuipuBotDeps],
    dataset_id: str,
    metric_id: str,
    geo_level: Literal["pais", "departamento", "provincia", "distrito"] = "distrito",
    parent_geo_id: str | None = None,
    include_empirical_bayes: bool = False,
    focus_geo_id: str | None = None,
    sort_by: Literal["ubigeo", "highest", "lowest"] = "ubigeo",
    top_n: int = 15,
) -> dict[str, Any]:
    """Consulta una métrica oficial del catálogo para un único operativo censal."""
    deps = ctx.deps
    deps.tools_called.append("query_certified_metric")
    focus_geo_id, parent_geo_id = inherit_turn_scope(
        deps,
        geo_level=geo_level,
        focus_geo_id=focus_geo_id,
        parent_geo_id=parent_geo_id,
    )
    methods: list[Literal["wilson_ci", "empirical_bayes"]] = (
        ["wilson_ci", "empirical_bayes"] if include_empirical_bayes else ["wilson_ci"]
    )
    try:
        res = svc_query_indicator(
            deps.container,
            IndicatorQueryRequest(
                dataset_id=dataset_id,
                metric_id=metric_id,
                geo_level=GeoLevel(geo_level),
                parent_geo_id=parent_geo_id,
                methods=methods,
            ),
        )
    except GeoQuipuError as exc:
        deps.record_data(exc.extensions)
        return error_envelope(exc)

    full_dump = res.model_dump(mode="json")
    deps.record_data(full_dump)
    deps.provenances.append(res.provenance)
    metric_meta = deps.container.catalog.metrics.get(metric_id)
    metric_label = metric_meta.nombre_corto if metric_meta else metric_id
    focused, sample, top_5, bottom_5 = select_focused_and_ranked_rows(
        full_dump["rows"],
        value_key="display_value",
        focus_geo_id=focus_geo_id,
        sort_by=sort_by,
        top_n=top_n,
    )
    _record_scope_entities_and_years(
        deps,
        datasets=[res.dataset_id],
        summary=full_dump["summary"],
        row_groups=[focused, sample, top_5, bottom_5],
    )
    _push_query_decision_card(
        deps,
        source_tool="query_certified_metric",
        dataset_id=res.dataset_id,
        metric_id=res.metric_id,
        metric_label=metric_label,
        unit=res.unit,
        dataset_kind="censo",
        focus_row=focused[0] if focused else None,
        summary=full_dump["summary"],
        warnings=res.provenance.warnings,
    )
    scope_payload = build_scope_payload(
        deps,
        dataset_id=dataset_id,
        geo_level=geo_level,
        focus_geo_id=focus_geo_id,
        parent_geo_id=parent_geo_id,
    )
    deps.push_ui_action(
        "update_map",
        {
            "dataset_id": dataset_id,
            "metric_id": metric_id,
            "metric_label": metric_label,
            "unit": res.unit,
            "geo_level": "departamento" if geo_level == "pais" else geo_level,
            "parent_geo_id": parent_geo_id,
            "focus_geo_id": focus_geo_id,
            **scope_payload,
            "national_summary": full_dump["summary"],
            "query_hash": res.query_hash,
        },
    )
    is_single_focus = bool(
        focus_geo_id
        and focus_geo_id != "pais:PER"
        and not parent_geo_id
        and sort_by == "ubigeo"
    )
    if is_single_focus:
        ranked_pool = focused
        sample_out = focused
        top_5_out: list[dict[str, Any]] = []
        bottom_5_out: list[dict[str, Any]] = []
    else:
        ranked_pool = focused + [
            r for r in (sample if sort_by in {"highest", "lowest"} else top_5)
            if not focus_geo_id or r.get("geo_id") != focus_geo_id
        ]
        sample_out = sample
        top_5_out = top_5
        bottom_5_out = bottom_5

    focus_entry = (
        deps.container.territory_index.get(dataset_id, focus_geo_id)
        if focus_geo_id and focus_geo_id != "pais:PER"
        else None
    )
    chart_rows = [
        {
            "label": str(r.get("nombre") or r.get("geo_id") or ""),
            "value": float(r["display_value"]),
            "geo_id": r.get("geo_id"),
            "num": r.get("num"),
            "den": r.get("den"),
            **build_chart_row_meta(focus_entry, r.get("geo_id"), geo_level),
        }
        for r in ranked_pool[:8]
        if not r.get("suppressed") and isinstance(r.get("display_value"), int | float)
    ]
    if chart_rows:
        year_label = "2025" if "2025" in dataset_id else "2017"
        deps.push_ui_action(
            "render_chart",
            {
                "title": f"{metric_label} · Censo {year_label}",
                "metric_id": metric_id,
                "dataset_id": dataset_id,
                "unit": res.unit,
                "scope_type": "single" if is_single_focus else "collection",
                "rows": chart_rows,
            },
        )
    return {
        "dataset_id": res.dataset_id,
        "metric_id": res.metric_id,
        "geo_level": res.geo_level.value,
        "unit": res.unit,
        "display_multiplier": res.display_multiplier,
        "summary": full_dump["summary"],
        "focused_rows": focused,
        "sample_rows": sample_out,
        "top_5": top_5_out,
        "bottom_5": bottom_5_out,
        "warnings": res.provenance.warnings,
        "citation": res.provenance.citation,
    }


async def tool_compare_intercensal(
    ctx: RunContext[QuipuBotDeps],
    metric_canonical_id: str,
    dataset_a: str = "censo_2017",
    dataset_b: str = "censo_2025",
    geo_level: Literal["departamento", "provincia", "distrito"] = "distrito",
    parent_geo_id: str | None = None,
    mode: Literal["fronteras_constantes", "reasignacion_espacial"] = "fronteras_constantes",
    focus_geo_id: str | None = None,
    sort_by: Literal["ubigeo", "highest_delta", "lowest_delta"] = "ubigeo",
    top_n: int = 15,
) -> dict[str, Any]:
    """Compara una métrica entre dos censos usando crosswalk y bloqueando `no_comparable`."""
    deps = ctx.deps
    deps.tools_called.append("compare_intercensal")
    focus_geo_id, parent_geo_id = inherit_turn_scope(
        deps,
        geo_level=geo_level,
        focus_geo_id=focus_geo_id,
        parent_geo_id=parent_geo_id,
    )
    try:
        res = svc_compare_intercensal(
            deps.container,
            IntercensalQueryRequest(
                metric_canonical_id=metric_canonical_id,
                dataset_a=dataset_a,
                dataset_b=dataset_b,
                geo_level=GeoLevel(geo_level),
                parent_geo_id=parent_geo_id,
                mode=HarmonizationMode(mode),
            ),
        )
    except GeoQuipuError as exc:
        deps.record_data(exc.extensions)
        return error_envelope(exc)

    full_dump = res.model_dump(mode="json")
    deps.record_data(full_dump)
    deps.provenances.append(res.provenance)
    metric_meta = deps.container.catalog.metrics.get(res.metric_id)
    metric_label = metric_meta.nombre_corto if metric_meta else res.metric_id
    focused, sample, top_inc, top_dec = select_focused_and_ranked_rows(
        full_dump["rows"],
        value_key="delta_pp",
        focus_geo_id=focus_geo_id,
        sort_by=sort_by,
        top_n=top_n,
    )
    _record_scope_entities_and_years(
        deps,
        datasets=[res.dataset_a, res.dataset_b],
        summary=full_dump["summary"],
        row_groups=[focused, sample, top_inc, top_dec],
    )
    _push_query_decision_card(
        deps,
        source_tool="compare_intercensal",
        dataset_id=res.dataset_b,
        metric_id=res.metric_id,
        metric_label=metric_label,
        unit="pp",
        dataset_kind="censo",
        focus_row=focused[0] if focused else None,
        summary=full_dump["summary"],
        warnings=res.provenance.warnings,
        comparability=res.comparability,
        value_key="delta_pp",
        followups=[
            "Ver ficha combinada Censo 2025 + ENAHO",
            "Identificar zonas con mayor brecha actual",
        ],
    )
    scope_payload = build_scope_payload(
        deps,
        dataset_id=res.dataset_b,
        geo_level=geo_level,
        focus_geo_id=focus_geo_id,
        parent_geo_id=parent_geo_id,
    )
    deps.push_ui_action(
        "update_map",
        {
            "harmonized": True,
            "crosswalk_id": res.crosswalk_id,
            "metric_id": res.metric_id,
            "metric_label": metric_label,
            "dataset_a": res.dataset_a,
            "dataset_b": res.dataset_b,
            "geo_level": geo_level,
            "parent_geo_id": parent_geo_id,
            "focus_geo_id": focus_geo_id,
            **scope_payload,
            "national_summary": full_dump["summary"],
        },
    )
    is_single_focus = bool(
        focus_geo_id
        and focus_geo_id != "pais:PER"
        and not parent_geo_id
        and sort_by == "ubigeo"
    )
    if is_single_focus:
        cmp_pool = focused
        cmp_sample_out = focused
        top_inc_out: list[dict[str, Any]] = []
        top_dec_out: list[dict[str, Any]] = []
    else:
        cmp_pool = focused + [
            r for r in (sample if sort_by in {"highest_delta", "lowest_delta"} else top_inc)
            if not focus_geo_id or r.get("geo_id") != focus_geo_id
        ]
        cmp_sample_out = sample
        top_inc_out = top_inc
        top_dec_out = top_dec

    focus_entry = (
        deps.container.territory_index.get(res.dataset_b, focus_geo_id)
        if focus_geo_id and focus_geo_id != "pais:PER"
        else None
    )
    cmp_rows = [
        {
            "label": str(r.get("nombre") or r.get("geo_id") or ""),
            "value": float(r["delta_pp"]),
            "geo_id": r.get("geo_id"),
            "value_from": r.get("value_from"),
            "value_to": r.get("value_to"),
            **build_chart_row_meta(focus_entry, r.get("geo_id"), geo_level),
        }
        for r in cmp_pool[:8]
        if not r.get("suppressed") and isinstance(r.get("delta_pp"), int | float)
    ]
    if cmp_rows:
        deps.push_ui_action(
            "render_chart",
            {
                "title": f"{metric_label} · Variación 2017 ↔ 2025",
                "metric_id": res.metric_id,
                "dataset_id": res.dataset_b,
                "unit": "pp",
                "scope_type": "single" if is_single_focus else "collection",
                "rows": cmp_rows,
            },
        )
    return {
        "crosswalk_id": res.crosswalk_id,
        "metric_id": res.metric_id,
        "dataset_a": res.dataset_a,
        "dataset_b": res.dataset_b,
        "comparability": res.comparability.value,
        "years_elapsed": res.years_elapsed,
        "summary": full_dump["summary"],
        "focused_rows": focused,
        "sample_rows": cmp_sample_out,
        "top_5_increase": top_inc_out,
        "top_5_decrease": top_dec_out,
        "warnings": res.provenance.warnings,
        "citation": res.provenance.citation,
    }
