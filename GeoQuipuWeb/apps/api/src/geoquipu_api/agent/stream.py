"""Streaming SSE de QuipuBot con verificación numérica y telemetría [SPEC-03 §4, ARCH-04 §4.3]."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field
from pydantic_ai import AgentRunResultEvent, UsageLimits
from pydantic_ai.exceptions import UsageLimitExceeded
from pydantic_ai.messages import (
    FunctionToolCallEvent,
    FunctionToolResultEvent,
    ModelMessage,
    PartDeltaEvent,
    PartStartEvent,
    TextPart,
    TextPartDelta,
)
from pydantic_ai.models import Model

from geoquipu_api.agent.guards import audit_quipubot_response
from geoquipu_api.agent.quipubot import (
    build_message_history,
    create_quipubot,
    resolve_quipubot_model,
)
from geoquipu_api.agent.tools import QuipuBotDeps
from geoquipu_api.deps import AppContainer
from geoquipu_api.telemetry import get_logger, get_tracer, record_agent_turn


class ChatHistoryMessage(BaseModel):
    """Mensaje previo en la conversación con QuipuBot."""

    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=8000)


class ChatStreamRequest(BaseModel):
    """Cuerpo de solicitud para `POST /api/v1/chat/stream`."""

    model_config = ConfigDict(extra="forbid")

    message: str = Field(..., min_length=1, max_length=4000)
    session_id: str | None = None
    history: list[ChatHistoryMessage] = Field(default_factory=list)
    dataset_id: str = "censo_2017"
    active_geo_id: str | None = None
    response_mode: Literal["concise", "visual"] = "concise"
    audience_mode: Literal["simple", "technical"] = "simple"
    user_profile: Literal[
        "general", "gestion_publica", "emprendedor", "periodista", "investigador"
    ] = "general"


def format_sse_event(event_id: int, event_name: str, data: dict[str, Any]) -> str:
    """Formatea un evento SSE estándar compatible con EventSource / fetch streaming."""
    encoded = json.dumps(data, ensure_ascii=False, default=str)
    return f"id: {event_id}\nevent: {event_name}\ndata: {encoded}\n\n"


def _chunk_text(text: str, chunk_size: int = 48) -> list[str]:
    if not text:
        return []
    return [text[i : i + chunk_size] for i in range(0, len(text), chunk_size)]


def _build_turn_prompt(req: ChatStreamRequest) -> str:
    context_lines = [f"[Contexto activo: operativo={req.dataset_id}"]
    if req.active_geo_id:
        context_lines.append(f", territorio_activo={req.active_geo_id}")
    if req.response_mode == "visual":
        context_lines.append(", modo=visual_mapa")
    else:
        context_lines.append(
            f", audiencia={req.audience_mode}, perfil={req.user_profile}"
        )
    context_lines.append("]")
    visual_note = ""
    if req.response_mode == "visual":
        visual_note = (
            "\n[INSTRUCCIÓN VISUAL: El usuario verá tu respuesta directamente sobre el mapa y "
            "sus esquemas al pasar el mouse. Llama a las herramientas correspondientes para "
            "actualizar el mapa y los datos; NO redactes párrafos ni listas largas de texto: "
            "limítate a un título breve de máximo 10 palabras salvo desambiguación o bloqueo "
            "metodológico.]"
        )
    elif req.audience_mode == "simple":
        visual_note = (
            "\n[MODO CIUDADANO: Explica con claridad en español cotidiano sin jerga estadística, "
            "destaca el dato clave, qué significa para decidir y sus cautelas.]"
        )
    return f"{''.join(context_lines)}{visual_note}\n{req.message}"


async def stream_quipubot_events(
    container: AppContainer,
    req: ChatStreamRequest,
    *,
    model_override: Model | str | None = None,
) -> AsyncIterator[str]:
    """Ejecuta un turno de QuipuBot emitiendo SSE con bloqueo anti-alucinación numérica."""
    t0 = time.perf_counter()
    event_id = 1
    tracer = get_tracer()
    logger = get_logger()

    def _next_sse(name: str, payload: dict[str, Any]) -> str:
        nonlocal event_id
        frame = format_sse_event(event_id, name, payload)
        event_id += 1
        return frame

    selected_model = model_override or resolve_quipubot_model(container.api_settings)
    model_label = str(getattr(selected_model, "model_name", None) or selected_model or "")
    if selected_model is None:
        yield _next_sse(
            "error",
            {
                "code": "LLM_NOT_CONFIGURED",
                "message": (
                    "QuipuBot no tiene un modelo LLM configurado "
                    "(establezca QUIPUBOT_MODEL_MAIN o QUIPUBOT_MODEL_FAST y su API key)."
                ),
            },
        )
        yield _next_sse(
            "done",
            {
                "session_id": req.session_id,
                "status": "error",
                "tools_called": [],
                "latency_ms": int((time.perf_counter() - t0) * 1000),
            },
        )
        return

    agent = create_quipubot(
        api_settings=container.api_settings,
        model=selected_model,
        catalog=container.catalog,
    )
    deps = QuipuBotDeps(container=container, default_dataset_id=req.dataset_id or "censo_2025")
    history: list[ModelMessage] = build_message_history(
        [m.model_dump() for m in req.history],
        max_messages=container.api_settings.quipubot_max_history_messages,
        max_tokens=container.api_settings.quipubot_max_history_tokens,
    )
    usage_limits = UsageLimits(tool_calls_limit=container.api_settings.quipubot_max_tool_calls)
    turn_prompt = _build_turn_prompt(req)
    emitted_ui_actions = 0
    tokens_in = 0
    tokens_out = 0
    blocked_calls = 0
    guard_retries = 0
    langfuse_cfg: tuple[str, str, str] | None = (
        (
            container.api_settings.langfuse_host,
            container.api_settings.langfuse_public_key,
            container.api_settings.langfuse_secret_key,
        )
        if (
            container.api_settings.langfuse_host
            and container.api_settings.langfuse_public_key
            and container.api_settings.langfuse_secret_key
        )
        else None
    )

    with tracer.start_as_current_span("quipubot.turn") as span:
        span.set_attribute("geoquipu.dataset_id", req.dataset_id)
        try:
            final_text = ""
            turn_messages: list[ModelMessage] = list(history)

            async with agent.run_stream_events(
                turn_prompt,
                message_history=history,
                deps=deps,
                usage_limits=usage_limits,
            ) as events:
                buffered_parts: list[str] = []
                async for ev in events:
                    if isinstance(ev, FunctionToolCallEvent):
                        yield _next_sse(
                            "tool_start",
                            {
                                "tool_call_id": ev.part.tool_call_id,
                                "tool": ev.part.tool_name,
                                "args": ev.part.args_as_dict()
                                if hasattr(ev.part, "args_as_dict")
                                else ev.part.args,
                            },
                        )
                    elif isinstance(ev, FunctionToolResultEvent):
                        content = ev.part.content
                        blocked = bool(isinstance(content, dict) and content.get("blocked"))
                        if blocked:
                            blocked_calls += 1
                        yield _next_sse(
                            "tool_end",
                            {
                                "tool_call_id": ev.part.tool_call_id,
                                "tool": ev.part.tool_name,
                                "blocked": blocked,
                            },
                        )
                        while emitted_ui_actions < len(deps.ui_actions):
                            action = deps.ui_actions[emitted_ui_actions]
                            emitted_ui_actions += 1
                            yield _next_sse("ui_action", action)
                    elif isinstance(ev, PartStartEvent) and isinstance(ev.part, TextPart):
                        if ev.part.content:
                            buffered_parts.append(ev.part.content)
                    elif isinstance(ev, PartDeltaEvent) and isinstance(ev.delta, TextPartDelta):
                        if ev.delta.content_delta:
                            buffered_parts.append(ev.delta.content_delta)
                    elif isinstance(ev, AgentRunResultEvent):
                        final_text = str(ev.result.output or "".join(buffered_parts))
                        turn_messages = list(ev.result.all_messages())
                        usage = ev.result.usage
                        tokens_in += int(usage.input_tokens or 0)
                        tokens_out += int(usage.output_tokens or 0)

            allowed_years = deps.collected_years or None
            guard = audit_quipubot_response(
                final_text,
                allowed_numbers=deps.collected_numbers,
                allowed_identifiers=deps.collected_identifiers,
                user_prompt=req.message,
                allowed_years=allowed_years,
                entity_values=deps.entity_values or None,
                summary_numbers=deps.summary_numbers or None,
            )
            final_guard_passed = guard.ok
            if not guard.ok:
                guard_retries = 1
                logger.warning(
                    "quipubot_numeric_guard_retry",
                    ungrounded=guard.ungrounded_tokens,
                    swapped=guard.swapped_entities,
                    epistemic=guard.epistemic_violations,
                )
                repair_prompt = (
                    f"CORRECCIÓN OBLIGATORIA: {guard.reason or 'Inconsistencia detectada'}. "
                    "Reescribe tu respuesta en español usando únicamente cifras exactas "
                    "asociadas al territorio y año consultados, sin afirmar causalidad ni dar "
                    "prescripciones categóricas."
                )
                retry_result = await agent.run(
                    repair_prompt,
                    message_history=turn_messages,
                    deps=deps,
                    usage_limits=usage_limits,
                )
                while emitted_ui_actions < len(deps.ui_actions):
                    action = deps.ui_actions[emitted_ui_actions]
                    emitted_ui_actions += 1
                    yield _next_sse("ui_action", action)
                retry_usage = retry_result.usage
                tokens_in += int(retry_usage.input_tokens or 0)
                tokens_out += int(retry_usage.output_tokens or 0)
                candidate_text = str(retry_result.output or "")
                guard_retry = audit_quipubot_response(
                    candidate_text,
                    allowed_numbers=deps.collected_numbers,
                    allowed_identifiers=deps.collected_identifiers,
                    user_prompt=req.message,
                    allowed_years=deps.collected_years or None,
                    entity_values=deps.entity_values or None,
                    summary_numbers=deps.summary_numbers or None,
                )
                final_guard_passed = guard_retry.ok
                if guard_retry.ok:
                    final_text = candidate_text
                else:
                    final_text = (
                        "No fue posible verificar numéricamente todos los valores de la respuesta "
                        "contra las herramientas oficiales en este turno. Por favor precisa el "
                        "indicador o territorio para consultarlo nuevamente."
                    )

            for chunk in _chunk_text(final_text):
                yield _next_sse("text_delta", {"delta": chunk})

            for card in deps.decision_cards:
                yield _next_sse("decision_card", card)

            for prov in deps.provenances:
                yield _next_sse("provenance", prov.model_dump(mode="json"))

            latency_ms = int((time.perf_counter() - t0) * 1000)
            disambiguated = any(
                action.get("type") == "disambiguate_territory" for action in deps.ui_actions
            )
            record_agent_turn(
                turn_id=req.session_id or uuid4().hex,
                model_name=model_label,
                tool_calls=len(deps.tools_called),
                guard_retries=guard_retries,
                guard_passed=final_guard_passed,
                latency_ms=latency_ms,
                usage={"input_tokens": tokens_in, "output_tokens": tokens_out},
                status="ok",
                tools_called=deps.tools_called,
                disambiguated=disambiguated,
                blocked_calls=blocked_calls,
                langfuse_cfg=langfuse_cfg,
            )
            yield _next_sse(
                "done",
                {
                    "session_id": req.session_id,
                    "status": "ok",
                    "tools_called": deps.tools_called,
                    "latency_ms": latency_ms,
                    "tokens_in": tokens_in,
                    "tokens_out": tokens_out,
                },
            )
        except UsageLimitExceeded:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            record_agent_turn(
                turn_id=req.session_id or uuid4().hex,
                model_name=model_label,
                tool_calls=len(deps.tools_called),
                guard_retries=guard_retries,
                guard_passed=False,
                latency_ms=latency_ms,
                usage={"input_tokens": tokens_in, "output_tokens": tokens_out},
                status="error",
                tools_called=deps.tools_called,
                disambiguated=any(
                    action.get("type") == "disambiguate_territory" for action in deps.ui_actions
                ),
                blocked_calls=blocked_calls,
                langfuse_cfg=langfuse_cfg,
            )
            yield _next_sse(
                "error",
                {
                    "code": "TOOL_LIMIT_EXCEEDED",
                    "message": (
                        "Se alcanzó el límite máximo de herramientas por turno "
                        f"({container.api_settings.quipubot_max_tool_calls})."
                    ),
                },
            )
            yield _next_sse(
                "done",
                {
                    "session_id": req.session_id,
                    "status": "error",
                    "tools_called": deps.tools_called,
                    "latency_ms": latency_ms,
                },
            )
        except Exception as exc:
            logger.exception("quipubot_stream_error", error=str(exc))
            latency_ms = int((time.perf_counter() - t0) * 1000)
            record_agent_turn(
                turn_id=req.session_id or uuid4().hex,
                model_name=model_label,
                tool_calls=len(deps.tools_called),
                guard_retries=guard_retries,
                guard_passed=False,
                latency_ms=latency_ms,
                usage={"input_tokens": tokens_in, "output_tokens": tokens_out},
                status="error",
                tools_called=deps.tools_called,
                disambiguated=any(
                    action.get("type") == "disambiguate_territory" for action in deps.ui_actions
                ),
                blocked_calls=blocked_calls,
                langfuse_cfg=langfuse_cfg,
            )
            yield _next_sse(
                "error",
                {
                    "code": "QUIPUBOT_ERROR",
                    "message": f"Error al procesar la consulta: {exc}",
                },
            )
            yield _next_sse(
                "done",
                {
                    "session_id": req.session_id,
                    "status": "error",
                    "tools_called": deps.tools_called,
                    "latency_ms": latency_ms,
                },
            )
