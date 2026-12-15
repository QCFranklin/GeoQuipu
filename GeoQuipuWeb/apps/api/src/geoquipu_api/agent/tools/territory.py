"""Herramientas de descubrimiento territorial, catálogo y metodología de QuipuBot [SPEC-03 §5]."""

from __future__ import annotations

from typing import Any

from pydantic_ai import RunContext

from geoquipu_api.agent.tools.context import QuipuBotDeps, build_scope_payload, error_envelope
from geoquipu_api.services import (
    get_methodology_note as svc_get_methodology_note,
)
from geoquipu_api.services import (
    get_territory_profile as svc_get_territory_profile,
)
from geoquipu_api.services import (
    resolve_territory as svc_resolve_territory,
)
from geoquipu_api.services import (
    search_semantic_catalog as svc_search_catalog,
)
from geoquipu_core import GeoQuipuError


async def tool_resolve_territory(
    ctx: RunContext[QuipuBotDeps],
    query: str,
    dataset_id: str | None = None,
    geo_level: str | None = None,
) -> dict[str, Any]:
    """Desambigua un nombre territorial o UBIGEO y adjunta conteos oficiales INEI."""
    deps = ctx.deps
    deps.tools_called.append("resolve_territory")
    resolved_dataset = dataset_id or deps.default_dataset_id
    deps.record_dataset_year(resolved_dataset)
    try:
        res = svc_resolve_territory(
            deps.container,
            query=query,
            dataset_id=resolved_dataset,
            geo_level=geo_level,
            limit=10,
            raise_on_ambiguous=False,
        )
    except GeoQuipuError as exc:
        deps.record_data(exc.extensions)
        return error_envelope(exc)

    data = res.model_dump(mode="json")
    if res.selected_geo_id and not res.ambiguous:
        try:
            profile = svc_get_territory_profile(
                deps.container,
                geo_id=res.selected_geo_id,
                dataset_id=resolved_dataset,
            )
            deps.last_resolved_geo_id = res.selected_geo_id
            deps.last_resolved_level = profile.territory.geo_level
            counts_dump = profile.official_counts.model_dump(mode="json")
            deps.record_entity_values(profile.territory.nombre, counts_dump)
            deps.record_entity_values(res.selected_geo_id, counts_dump)
            data["official_counts"] = counts_dump
            data["resolved_name"] = profile.territory.nombre
            data["resolved_level"] = profile.territory.geo_level
            data["citation"] = profile.provenance.citation
            isolated_geo_id = (
                None if profile.territory.geo_level == "pais" else res.selected_geo_id
            )
            resolved_level = (
                "departamento"
                if profile.territory.geo_level == "pais"
                else profile.territory.geo_level
            )
            scope_payload = build_scope_payload(
                deps,
                dataset_id=resolved_dataset,
                geo_level=resolved_level,
                focus_geo_id=isolated_geo_id,
                parent_geo_id=None,
            )
            deps.push_ui_action(
                "update_map",
                {
                    "dataset_id": resolved_dataset,
                    "metric_id": "agg_pob_censada",
                    "metric_label": (
                        f"Población en {profile.territory.nombre}"
                        if isolated_geo_id
                        else "Población del Perú"
                    ),
                    "unit": "count",
                    "geo_level": resolved_level,
                    "parent_geo_id": None,
                    "focus_geo_id": res.selected_geo_id,
                    **scope_payload,
                    "focus_name": profile.territory.nombre,
                    "territory_counts": counts_dump,
                },
            )
            year_label = "2025" if "2025" in resolved_dataset else "2017"
            overview_rows = [
                {
                    "label": label,
                    "value": counts_dump[key],
                    "geo_id": res.selected_geo_id,
                    "geo_level": profile.territory.geo_level,
                    "nombre_prov": profile.territory.nombre_prov,
                    "nombre_dpto": profile.territory.nombre_dpto,
                }
                for key, label in (
                    ("pob_censada", "Población"),
                    ("hogares", "Hogares"),
                    ("viviendas_empadronadas", "Viviendas"),
                )
                if isinstance(counts_dump.get(key), int | float)
            ]
            if overview_rows:
                deps.push_ui_action(
                    "render_chart",
                    {
                        "title": f"{profile.territory.nombre} · Censo {year_label}",
                        "operation": "territory_overview",
                        "dataset_id": resolved_dataset,
                        "unit": "count",
                        "scope_type": "single" if isolated_geo_id else "collection",
                        "rows": overview_rows,
                    },
                )
        except Exception:
            pass

    deps.record_data(data)
    if res.ambiguous and res.candidates:
        deps.push_ui_action(
            "disambiguate_territory",
            {
                "query": query,
                "dataset_id": resolved_dataset,
                "candidates": data["candidates"][:8],
            },
        )
    return data


async def tool_search_semantic_catalog(
    ctx: RunContext[QuipuBotDeps],
    query: str,
    dataset_id: str | None = None,
    dominio: str | None = None,
) -> dict[str, Any]:
    """Busca métricas certificadas en el catálogo semántico por lenguaje natural o dominio."""
    deps = ctx.deps
    deps.tools_called.append("search_semantic_catalog")
    matches = svc_search_catalog(
        deps.container,
        query=query,
        dataset_id=dataset_id,
        dominio=dominio,
        limit=10,
    )
    items = [m.model_dump(mode="json") for m in matches]
    deps.record_data(items)
    return {"query": query, "count": len(items), "metrics": items}


async def tool_get_methodology_note(
    ctx: RunContext[QuipuBotDeps],
    metric_id: str | None = None,
    nota_id: str | None = None,
) -> dict[str, Any]:
    """Obtiene notas metodológicas oficiales, definición de universo y reglas intercensales."""
    deps = ctx.deps
    deps.tools_called.append("get_methodology_note")
    try:
        res = svc_get_methodology_note(deps.container, metric_id=metric_id, nota_id=nota_id)
    except GeoQuipuError as exc:
        deps.record_data(exc.extensions)
        return error_envelope(exc)
    data = res.model_dump(mode="json")
    deps.record_data(data)
    return data
