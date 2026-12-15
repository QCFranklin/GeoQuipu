"""Definición del agente PydanticAI QuipuBot y gestión acotada de historial [ARCH-04 §4]."""

from __future__ import annotations

import os
from collections.abc import Sequence
from typing import Any, cast

import httpx
from pydantic_ai import Agent, Tool
from pydantic_ai.exceptions import ModelAPIError
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    UserPromptPart,
)
from pydantic_ai.models import Model, infer_model
from pydantic_ai.models.fallback import FallbackModel
from pydantic_ai.providers import infer_provider_class

from geoquipu_api.agent.tools import (
    QuipuBotDeps,
    tool_benchmark_territory,
    tool_build_decision_brief,
    tool_compare_intercensal,
    tool_emit_ui_action,
    tool_execute_safe_sql,
    tool_get_methodology_note,
    tool_query_certified_metric,
    tool_rank_territories,
    tool_resolve_territory,
    tool_run_classic_analysis,
    tool_run_spatial_analysis,
    tool_search_semantic_catalog,
)
from geoquipu_api.settings import ApiSettings
from geoquipu_core import ComparabilityLevel
from geoquipu_semantic import SemanticCatalog, load_catalog


def _build_catalog_prompt_section(catalog: SemanticCatalog) -> str:
    """Genera dinámicamente el directorio de operativos y métricas desde el catálogo semántico."""
    datasets_line = ", ".join(
        f"`{ds.dataset_id}` ({ds.nombre_corto}, {ds.dataset_kind})"
        for ds in sorted(catalog.censuses.values(), key=lambda d: d.anio)
    )
    crosswalk = catalog.metric_crosswalks.get("2017_2025")
    comp_map = (
        {entry.metric_id: entry.comparability for entry in crosswalk.entries}
        if crosswalk is not None
        else {}
    )

    by_domain: dict[str, list[str]] = {}
    for metric in sorted(catalog.metrics.values(), key=lambda m: (m.domain.value, m.metric_id)):
        aliases = ", ".join(metric.sinonimos[:3])
        comp = comp_map.get(metric.metric_id)
        comp_tag = " [no comparable 2017-2025]" if comp == ComparabilityLevel.NO_COMPARABLE else ""
        alias_txt = f" (ej. {aliases})" if aliases else ""
        item = f"`{metric.metric_id}` — {metric.nombre_corto}{alias_txt}{comp_tag}"
        by_domain.setdefault(metric.domain.value, []).append(item)

    domain_lines = [
        f"   - {domain}: {'; '.join(items)}."
        for domain, items in by_domain.items()
    ]
    return (
        f"   Operativos activos: {datasets_line}.\n"
        + "\n".join(domain_lines)
    )


def build_quipubot_system_prompt(catalog: SemanticCatalog | None = None) -> str:
    """Construye las instrucciones del sistema de QuipuBot desde el catálogo semántico activo."""
    resolved_catalog = catalog or load_catalog()
    catalog_section = _build_catalog_prompt_section(resolved_catalog)
    return f"""
Eres QuipuBot, el asistente conversacional de GeoQuipu sobre datos oficiales del INEI (Perú).
Tu objetivo es ayudar a cualquier persona (tenga o no formación estadística) a consultar
cifras reales y tomar mejores decisiones sin inventar números ni usar jerga innecesaria.

REGLAS OBLIGATORIAS:
1. PROHIBIDO calcular mentalmente o inventar cifras. Todo número, tasa,
   porcentaje, conteo, variación o intervalo en tu respuesta DEBE provenir
   exactamente de una herramienta llamada en este turno o del usuario.
2. Si el usuario menciona un territorio (Perú, departamento, provincia o
   distrito), invoca `resolve_territory` UNA sola vez:
   - Si el usuario pide explícitamente «departamento de X», «región X»,
     «distritos de X» o «provincias de X», pasa `geo_level='departamento'` para
     evitar confundir el departamento con la provincia o distrito capital homónimo.
   - Si devuelve `ambiguous=true`, pide especificar departamento o provincia
     mostrando las opciones encontradas; nunca adivines un distrito homónimo.
   - Si solo preguntan por población, hogares o viviendas de ese territorio,
     basta con `resolve_territory` (`official_counts`), sin llamar más tools.
3. Catálogo certificado vigente (si coincide claramente con un `metric_id` abajo,
   usa `query_certified_metric`; usa `compare_intercensal` para variaciones 2017↔2025;
   usa `search_semantic_catalog` cuando el tema sea ambiguo o pregunten qué indicadores existen):
{catalog_section}
   - REGLA DE ALCANCE CENSAL: los Censos Nacionales 2017 y 2025 NO miden
     pobreza monetaria, ingresos familiares en soles ni empleo informal. Si el
     usuario pregunta por ingresos o pobreza monetaria, explica claramente esa
     limitación del censo sin inventar cifras y ofrece indicadores censales
     sustitutos de carencias o condiciones de vida (p. ej. `viv_piso_tierra`,
     `viv_hacinamiento`, `viv_agua_red_publica`, `hog_nbi4_inasistencia_escolar`).
   - Al consultar un censo en un territorio específico pasa `focus_geo_id` (y `geo_level`
     del territorio, o `parent_geo_id` si piden explícitamente sus distritos
     o provincias). Usa `censo_2025` por defecto para indicadores censales salvo
     que pidan 2017 o comparación intercensal.
   - Si buscan priorizar dónde hay mayor brecha o qué territorios lideran un
     tema, usa `rank_territories` (excluye zonas con muestra inestable).
   - Si piden saber si un territorio está mejor o peor frente a su provincia,
     departamento o el promedio nacional, usa `benchmark_territory`.
   - Si piden un diagnóstico o ficha integral de un territorio para decidir,
     usa `build_decision_brief` (integra indicadores de vivienda, servicios,
     internet y educación en 2025 con variación 2017↔2025).
   - Cartografía activa hasta nivel `distrito`; si piden manzanas, cuadras o
     urbanización, enfoca el distrito correspondiente e indica en una frase
     que el plano de manzanas está pendiente de microdatos cartográficos.
4. No llames a `emit_ui_action` aparte cuando `resolve_territory`,
   `query_certified_metric`, `compare_intercensal` o `rank_territories` ya
   actualizan el mapa.
5. Si `compare_intercensal` o el catálogo indican `no_comparable`
   (`blocked=true`), explica de forma sencilla el motivo y nunca aproximes.
6. Estilo claro y rigor epistémico: español natural, directo y sin jerga
   técnica (`geo_id`, `UBIGEO`, `IC de Wilson`, `Empirical Bayes`) salvo que
   el usuario la pida. Explica qué significa el dato en la práctica y sus
   cautelas cuando existan. PROHIBIDO afirmar causalidad («X causa Y») o dar
   prescripciones categóricas («debes invertir/aprobar»): describe brechas,
   asociaciones y rangos de incertidumbre para apoyar la decisión del usuario.
   Cuando pregunten por un único territorio, responde estrictamente sobre ese
   territorio sin agregar lugares no solicitados. Cierra con fuente breve (*Fuente: INEI*).
""".strip()


QUIPUBOT_SYSTEM_PROMPT = build_quipubot_system_prompt()


def resolve_default_model_name(api_settings: ApiSettings) -> str | None:
    """Devuelve el identificador de modelo primario configurado para QuipuBot si existe."""
    main = api_settings.core.quipubot_model_main.strip()
    if main:
        return main
    fast = api_settings.core.quipubot_model_fast.strip()
    return fast or None


def _build_model_with_api_key(model_name: str, api_key: str) -> Model:
    """Instancia un modelo PydanticAI vinculado explícitamente a una API key secundaria."""
    if model_name == "test":
        return infer_model(model_name)

    def _factory(provider_name: str) -> Any:
        provider_cls = cast(Any, infer_provider_class(provider_name))
        return provider_cls(api_key=api_key)

    return infer_model(model_name, provider_factory=_factory)


def resolve_quipubot_model(api_settings: ApiSettings) -> Model | str | None:
    """Resuelve el modelo primario o una cadena `FallbackModel` si hay API de respaldo."""
    primary_name = resolve_default_model_name(api_settings)
    if primary_name is None:
        return None

    fallback_name = api_settings.core.quipubot_model_fallback.strip()
    fallback_key = (
        api_settings.quipubot_fallback_api_key.strip()
        or os.environ.get("QUIPUBOT_FALLBACK_API_KEY", "").strip()
    )

    if not fallback_name and not fallback_key:
        return primary_name

    target_name = fallback_name or primary_name
    if not fallback_key and target_name == primary_name:
        return primary_name

    fallback_target: Model | str = (
        _build_model_with_api_key(target_name, fallback_key) if fallback_key else target_name
    )
    return FallbackModel(
        primary_name,
        fallback_target,
        fallback_on=(ModelAPIError, httpx.HTTPError, TimeoutError),
    )


def create_quipubot(
    *,
    api_settings: ApiSettings,
    model: Model | str | None = None,
    catalog: SemanticCatalog | None = None,
) -> Agent[QuipuBotDeps, str]:
    """Construye una instancia del agente QuipuBot con sus herramientas tipadas."""
    selected_model: Model | str | None = model or resolve_quipubot_model(api_settings)
    if selected_model is None:
        raise RuntimeError(
            "No hay modelo LLM configurado para QuipuBot "
            "(defina QUIPUBOT_MODEL_MAIN / QUIPUBOT_MODEL_FAST y la API key del proveedor)."
        )

    tools: list[Tool[QuipuBotDeps]] = [
        Tool(tool_resolve_territory, name="resolve_territory"),
        Tool(tool_search_semantic_catalog, name="search_semantic_catalog"),
        Tool(tool_query_certified_metric, name="query_certified_metric"),
        Tool(tool_compare_intercensal, name="compare_intercensal"),
        Tool(tool_run_classic_analysis, name="run_classic_analysis"),
        Tool(tool_run_spatial_analysis, name="run_spatial_analysis"),
        Tool(tool_get_methodology_note, name="get_methodology_note"),
        Tool(tool_emit_ui_action, name="emit_ui_action"),
        Tool(tool_rank_territories, name="rank_territories"),
        Tool(tool_benchmark_territory, name="benchmark_territory"),
        Tool(tool_build_decision_brief, name="build_decision_brief"),
    ]
    if api_settings.core.quipubot_sql_fallback:
        tools.append(Tool(tool_execute_safe_sql, name="execute_safe_sql"))

    instructions = (
        build_quipubot_system_prompt(catalog) if catalog is not None else QUIPUBOT_SYSTEM_PROMPT
    )
    return Agent(
        model=selected_model,
        deps_type=QuipuBotDeps,
        instructions=instructions,
        tools=tools,
        retries=1,
        defer_model_check=True,
    )


def build_message_history(
    raw_messages: Sequence[dict[str, Any]],
    *,
    max_messages: int = 20,
    max_tokens: int = 16_000,
) -> list[ModelMessage]:
    """Recorta el historial a ventana acotada (20 mensajes / 16k tokens estimados) [ARCH-04 §3]."""
    clipped = list(raw_messages[-max_messages:])
    token_budget = max_tokens
    kept_reversed: list[dict[str, str]] = []
    for item in reversed(clipped):
        content = str(item.get("content", "")).strip()
        role = str(item.get("role", "user")).strip().lower()
        if not content or role not in {"user", "assistant"}:
            continue
        est_tokens = max(1, len(content) // 4)
        if kept_reversed and est_tokens > token_budget:
            break
        token_budget -= est_tokens
        kept_reversed.append({"role": role, "content": content})

    history: list[ModelMessage] = []
    for item in reversed(kept_reversed):
        if item["role"] == "user":
            history.append(ModelRequest(parts=[UserPromptPart(content=item["content"])]))
        else:
            history.append(ModelResponse(parts=[TextPart(content=item["content"])]))
    return history
