"""Herramientas de análisis estadístico clásico/espacial, acciones UI y SQL seguro [SPEC-03 §5]."""

from __future__ import annotations

from typing import Any, Literal

from pydantic_ai import RunContext

from geoquipu_api.agent.tools.context import QuipuBotDeps, error_envelope
from geoquipu_api.services import (
    execute_safe_sql as svc_execute_safe_sql,
)
from geoquipu_api.services import (
    run_classic_analysis_async as svc_run_classic_async,
)
from geoquipu_api.services import (
    run_spatial_analysis_async as svc_run_spatial_async,
)
from geoquipu_api.services.contracts import (
    ClassicStatsRequest,
    JobQueuedResponse,
    SpatialStatsRequest,
)
from geoquipu_core import AnalysisProvenance, GeoLevel, GeoQuipuError


async def tool_run_classic_analysis(
    ctx: RunContext[QuipuBotDeps],
    operation: Literal["wilson_ci", "empirical_bayes"],
    dataset_id: str = "censo_2017",
    metric_id: str | None = None,
    agg_ratio: Literal["hogares_sobre_pob", "viviendas_sobre_pob"] | None = None,
    geo_level: Literal["departamento", "provincia", "distrito"] = "distrito",
    parent_geo_id: str | None = None,
    confidence: float = 0.95,
) -> dict[str, Any]:
    """Ejecuta `wilson_ci` o `empirical_bayes` reportando IC, bajas confiabilidades y supresión."""
    deps = ctx.deps
    deps.tools_called.append("run_classic_analysis")
    params = {"confidence": confidence} if operation == "wilson_ci" else {"by_parent": True}
    try:
        res = await svc_run_classic_async(
            deps.container,
            ClassicStatsRequest(
                operation=operation,
                params=params,
                dataset_id=dataset_id,
                metric_id=metric_id,
                agg_ratio=agg_ratio,
                geo_level=GeoLevel(geo_level),
                parent_geo_id=parent_geo_id,
            ),
        )
    except GeoQuipuError as exc:
        deps.record_data(exc.extensions)
        return error_envelope(exc)

    if isinstance(res, JobQueuedResponse):
        queued = res.model_dump(mode="json")
        deps.record_data(queued)
        return {"queued": True, **queued}

    deps.record_data(res)
    prov = AnalysisProvenance.model_validate(res["provenance"])
    deps.provenances.append(prov)
    deps.push_ui_action(
        "render_chart",
        {"operation": operation, "dataset_id": dataset_id, "metric_id": metric_id or agg_ratio},
    )
    return {
        "operation": operation,
        "summary": res.get("summary"),
        "warnings": res.get("warnings", []),
        "sample_values": res.get("values", [])[:15],
        "citation": prov.citation,
    }


async def tool_run_spatial_analysis(
    ctx: RunContext[QuipuBotDeps],
    operation: Literal["moran_global", "lisa_local"],
    dataset_id: str = "censo_2017",
    metric_id: str | None = None,
    agg_field: Literal[
        "pob_censada",
        "hogares",
        "viviendas_empadronadas",
        "hogares_sobre_pob",
        "viviendas_sobre_pob",
    ]
    | None = None,
    geo_level: Literal["departamento", "provincia", "distrito"] = "distrito",
    parent_geo_id: str | None = None,
    permutations: int = 999,
    alpha: float = 0.05,
) -> dict[str, Any]:
    """Ejecuta `moran_global` o `lisa_local` con FDR, semilla 42 y manejo de islas."""
    deps = ctx.deps
    deps.tools_called.append("run_spatial_analysis")
    params: dict[str, Any] = {"permutations": permutations, "seed": 42}
    if operation == "lisa_local":
        params["alpha"] = alpha
        params["apply_fdr"] = True

    try:
        res = await svc_run_spatial_async(
            deps.container,
            SpatialStatsRequest(
                operation=operation,
                params=params,
                dataset_id=dataset_id,
                metric_id=metric_id,
                agg_field=agg_field,
                geo_level=GeoLevel(geo_level),
                parent_geo_id=parent_geo_id,
            ),
        )
    except GeoQuipuError as exc:
        deps.record_data(exc.extensions)
        return error_envelope(exc)

    if isinstance(res, JobQueuedResponse):
        queued = res.model_dump(mode="json")
        deps.record_data(queued)
        return {"queued": True, **queued}

    deps.record_data(res)
    prov = AnalysisProvenance.model_validate(res["provenance"])
    deps.provenances.append(prov)
    if operation == "lisa_local":
        deps.push_ui_action(
            "update_map",
            {
                "layer": "lisa_clusters",
                "dataset_id": dataset_id,
                "metric_id": metric_id or agg_field,
                "geo_level": geo_level,
            },
        )
    else:
        deps.push_ui_action(
            "render_chart",
            {
                "chart": "moran_scatter",
                "dataset_id": dataset_id,
                "metric_id": metric_id or agg_field,
                "geo_level": geo_level,
            },
        )
    significant_sample = [
        r for r in res.get("values", []) if isinstance(r, dict) and r.get("significant")
    ][:15]
    return {
        "operation": operation,
        "summary": res.get("summary"),
        "warnings": res.get("warnings", []),
        "significant_sample": significant_sample,
        "citation": prov.citation,
    }


async def tool_emit_ui_action(
    ctx: RunContext[QuipuBotDeps],
    action_type: Literal[
        "update_map",
        "render_chart",
        "open_table",
        "navigate_to",
        "open_profile",
        "disambiguate_territory",
    ],
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Envía una acción sincronizada a la interfaz web (mapa, gráfico, tabla o ficha)."""
    deps = ctx.deps
    deps.tools_called.append("emit_ui_action")
    deps.push_ui_action(action_type, payload)
    return {"accepted": True, "type": action_type}


async def tool_execute_safe_sql(
    ctx: RunContext[QuipuBotDeps],
    sql: str,
) -> dict[str, Any]:
    """Respaldo SQL SELECT validado por AST; deshabilitado salvo QUIPUBOT_SQL_FALLBACK=true."""
    deps = ctx.deps
    deps.tools_called.append("execute_safe_sql")
    try:
        res = svc_execute_safe_sql(deps.container, sql)
    except GeoQuipuError as exc:
        deps.record_data(exc.extensions)
        return error_envelope(exc)

    deps.record_data(res)
    prov = AnalysisProvenance.model_validate(res["provenance"])
    deps.provenances.append(prov)
    return res
