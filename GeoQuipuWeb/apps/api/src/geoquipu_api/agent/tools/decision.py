"""Herramientas de apoyo a decisiones (ranking, benchmark y ficha combinada) [SPEC-03 §5]."""

from __future__ import annotations

from typing import Any, Literal

from pydantic_ai import RunContext

from geoquipu_api.agent.tools.context import (
    QuipuBotDeps,
    build_scope_payload,
    error_envelope,
)
from geoquipu_api.services import (
    benchmark_territory as svc_benchmark_territory,
)
from geoquipu_api.services import (
    build_decision_brief as svc_build_decision_brief,
)
from geoquipu_api.services import (
    rank_territories as svc_rank_territories,
)
from geoquipu_api.services.contracts import (
    DecisionBriefRequest,
    TerritoryBenchmarkRequest,
    TerritoryRankRequest,
)
from geoquipu_api.services.plain_caveats import format_plain_metric_value
from geoquipu_core import GeoLevel, GeoQuipuError


async def tool_rank_territories(
    ctx: RunContext[QuipuBotDeps],
    metric_id: str,
    dataset_id: str = "censo_2025",
    geo_level: Literal["departamento", "provincia", "distrito"] = "distrito",
    parent_geo_id: str | None = None,
    goal: Literal["highest_need", "best_performing", "highest", "lowest"] = "highest_need",
    limit: int = 10,
    exclude_unreliable: bool = True,
) -> dict[str, Any]:
    """Ordena territorios por brecha/prioridad excluyendo unidades suprimidas o inestables."""
    deps = ctx.deps
    deps.tools_called.append("rank_territories")
    effective_parent = parent_geo_id
    if (
        effective_parent is None
        and deps.last_resolved_geo_id
        and deps.last_resolved_level
        and (
            (
                deps.last_resolved_level == "departamento"
                and geo_level in {"provincia", "distrito"}
            )
            or (deps.last_resolved_level == "provincia" and geo_level == "distrito")
        )
    ):
        effective_parent = deps.last_resolved_geo_id

    try:
        res = svc_rank_territories(
            deps.container,
            TerritoryRankRequest(
                dataset_id=dataset_id,
                metric_id=metric_id,
                geo_level=GeoLevel(geo_level),
                parent_geo_id=effective_parent,
                goal=goal,
                limit=max(1, min(limit, 50)),
                exclude_unreliable=exclude_unreliable,
            ),
        )
    except GeoQuipuError as exc:
        deps.record_data(exc.extensions)
        return error_envelope(exc)

    dump = res.model_dump(mode="json")
    deps.record_data(dump)
    deps.record_dataset_year(res.dataset_id)
    deps.record_summary_data({"reference_value": res.reference_value})
    for item in res.items:
        item_dump = item.model_dump(mode="json")
        deps.record_entity_values(item.nombre, item_dump)
        deps.record_entity_values(item.geo_id, item_dump)
    deps.provenances.append(res.provenance)

    if res.dataset_kind == "censo":
        scope_payload = build_scope_payload(
            deps,
            dataset_id=res.dataset_id,
            geo_level=res.resolved_geo_level.value,
            focus_geo_id=res.items[0].geo_id if res.items else None,
            parent_geo_id=effective_parent,
        )
        deps.push_ui_action(
            "update_map",
            {
                "dataset_id": res.dataset_id,
                "metric_id": res.metric_id,
                "metric_label": res.metric_name,
                "unit": res.unit,
                "geo_level": res.resolved_geo_level.value,
                "parent_geo_id": effective_parent,
                "focus_geo_id": res.items[0].geo_id if res.items else None,
                **scope_payload,
            },
        )

    chart_rows = [
        {
            "label": item.nombre,
            "value": item.display_value,
            "geo_id": item.geo_id,
            "geo_level": res.resolved_geo_level.value,
        }
        for item in res.items[:10]
    ]
    if chart_rows:
        deps.push_ui_action(
            "render_chart",
            {
                "title": f"Ranking · {res.metric_name}",
                "metric_id": res.metric_id,
                "dataset_id": res.dataset_id,
                "unit": res.unit,
                "scope_type": "collection",
                "rows": chart_rows,
            },
        )

    top_item = res.items[0] if res.items else None
    headline = (
        f"Ranking de {res.metric_name}: lidera {top_item.nombre} "
        f"({format_plain_metric_value(top_item.display_value, res.unit)})"
        if top_item is not None
        else f"Ranking de {res.metric_name}"
    )
    metric_meta = deps.container.catalog.metrics.get(res.metric_id)
    deps.push_decision_card(
        {
            "headline": headline,
            "meaning_plain": (
                metric_meta.plain_explanation
                if metric_meta and metric_meta.plain_explanation
                else res.plain_summary
            ),
            "trust_level": res.trust.trust_level,
            "badge_label": res.trust.badge_label,
            "caveats": res.trust.plain_warnings,
            "followups": [
                "Comparar el territorio líder con su departamento y el país",
                "Generar ficha multidimensional 2017↔2025",
            ],
            "source_tool": "rank_territories",
            "dataset_id": res.dataset_id,
            "metric_id": res.metric_id,
            "focus_geo_id": top_item.geo_id if top_item else effective_parent,
        }
    )
    return dump


async def tool_benchmark_territory(
    ctx: RunContext[QuipuBotDeps],
    metric_id: str,
    focus_geo_id: str | None = None,
    dataset_id: str = "censo_2025",
) -> dict[str, Any]:
    """Contrasta un territorio frente a su provincia, departamento y promedio nacional."""
    deps = ctx.deps
    deps.tools_called.append("benchmark_territory")
    target_geo_id = focus_geo_id or deps.last_resolved_geo_id or "pais:PER"
    try:
        res = svc_benchmark_territory(
            deps.container,
            TerritoryBenchmarkRequest(
                dataset_id=dataset_id,
                metric_id=metric_id,
                focus_geo_id=target_geo_id,
            ),
        )
    except GeoQuipuError as exc:
        deps.record_data(exc.extensions)
        return error_envelope(exc)

    dump = res.model_dump(mode="json")
    deps.record_data(dump)
    deps.record_dataset_year(res.dataset_id)
    deps.record_entity_values(res.focus_nombre, {"display_value": res.focus_value})
    deps.record_entity_values(res.focus_geo_id, {"display_value": res.focus_value})
    for ref in res.references:
        ref_dump = ref.model_dump(mode="json")
        deps.record_entity_values(ref.nombre, ref_dump)
        deps.record_entity_values(ref.geo_id, ref_dump)
        deps.record_summary_data(ref_dump)
    deps.provenances.append(res.provenance)

    chart_rows = []
    if res.focus_value is not None:
        chart_rows.append(
            {
                "label": res.focus_nombre,
                "value": res.focus_value,
                "geo_id": res.focus_geo_id,
                "geo_level": res.resolved_geo_level.value,
            }
        )
    for ref in res.references:
        if ref.display_value is not None:
            chart_rows.append(
                {
                    "label": ref.nombre,
                    "value": ref.display_value,
                    "geo_id": ref.geo_id,
                    "geo_level": ref.geo_level,
                }
            )
    if chart_rows:
        deps.push_ui_action(
            "render_chart",
            {
                "title": f"Benchmark · {res.metric_name}",
                "metric_id": res.metric_id,
                "dataset_id": res.dataset_id,
                "unit": res.unit,
                "scope_type": "collection",
                "rows": chart_rows,
            },
        )

    deps.push_decision_card(
        {
            "headline": (
                f"{res.focus_nombre}: {format_plain_metric_value(res.focus_value, res.unit)} "
                f"({res.metric_name})"
            ),
            "meaning_plain": res.plain_summary,
            "trust_level": res.trust.trust_level,
            "badge_label": res.trust.badge_label,
            "caveats": res.trust.plain_warnings,
            "followups": [
                "Ver qué territorios lideran esta brecha en su ámbito",
                "Generar ficha multidimensional Censo 2017↔2025",
            ],
            "source_tool": "benchmark_territory",
            "dataset_id": res.dataset_id,
            "metric_id": res.metric_id,
            "focus_geo_id": res.focus_geo_id,
        }
    )
    return dump


async def tool_build_decision_brief(
    ctx: RunContext[QuipuBotDeps],
    focus_geo_id: str | None = None,
    dataset_id: str = "censo_2025",
    compare_dataset_id: str | None = "censo_2017",
    metric_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Arma una ficha multidimensional de decisión sobre Censos 2017 y 2025."""
    deps = ctx.deps
    deps.tools_called.append("build_decision_brief")
    target_geo_id = focus_geo_id or deps.last_resolved_geo_id or "pais:PER"
    try:
        res = svc_build_decision_brief(
            deps.container,
            DecisionBriefRequest(
                focus_geo_id=target_geo_id,
                dataset_id=dataset_id,
                compare_dataset_id=compare_dataset_id,
                metric_ids=metric_ids or [],
            ),
        )
    except GeoQuipuError as exc:
        deps.record_data(exc.extensions)
        return error_envelope(exc)

    dump = res.model_dump(mode="json")
    deps.record_data(dump)
    deps.record_dataset_year(dataset_id)
    if compare_dataset_id:
        deps.record_dataset_year(compare_dataset_id)
    for entry in res.census_indicators:
        entry_dump = entry.model_dump(mode="json")
        deps.record_entity_values(entry.territory_name, entry_dump)
        deps.record_entity_values(entry.geo_id, entry_dump)
        deps.record_summary_data({"national_value": entry.national_value})
    deps.provenances.extend(res.provenances)

    summary_parts = []
    if res.census_indicators:
        first_c = res.census_indicators[0]
        summary_parts.append(
            f"{first_c.metric_name}: "
            f"{format_plain_metric_value(first_c.display_value, first_c.unit)} ({dataset_id})"
        )

    worst_trust = "alta"
    badge = "Dato censal oficial"
    for entry in res.census_indicators:
        if entry.trust.trust_level == "precaucion":
            worst_trust = "precaucion"
            badge = entry.trust.badge_label
            break
        if entry.trust.trust_level == "media":
            worst_trust = "media"
            badge = entry.trust.badge_label

    deps.push_decision_card(
        {
            "headline": f"Ficha territorial de {res.focus_nombre}",
            "meaning_plain": " · ".join(summary_parts) if summary_parts else res.focus_nombre,
            "trust_level": worst_trust,
            "badge_label": badge,
            "caveats": res.plain_caveats,
            "followups": res.suggested_followups,
            "source_tool": "build_decision_brief",
            "dataset_id": dataset_id,
            "metric_id": (
                res.census_indicators[0].metric_id if res.census_indicators else None
            ),
            "focus_geo_id": res.focus_geo_id,
        }
    )
    return dump
