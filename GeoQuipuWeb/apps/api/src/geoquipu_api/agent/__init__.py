"""Agente QuipuBot sobre PydanticAI, herramientas deterministas y streaming SSE."""

from geoquipu_api.agent.guards import (
    NumericGuardResult,
    audit_quipubot_response,
    resolve_template_slots,
    verify_entity_number_binding,
    verify_epistemic_safety,
    verify_response_numbers,
)
from geoquipu_api.agent.quipubot import (
    QUIPUBOT_SYSTEM_PROMPT,
    build_message_history,
    build_quipubot_system_prompt,
    create_quipubot,
    resolve_default_model_name,
    resolve_quipubot_model,
)
from geoquipu_api.agent.stream import (
    ChatHistoryMessage,
    ChatStreamRequest,
    stream_quipubot_events,
)
from geoquipu_api.agent.tools import QuipuBotDeps

__all__ = [
    "QUIPUBOT_SYSTEM_PROMPT",
    "ChatHistoryMessage",
    "ChatStreamRequest",
    "NumericGuardResult",
    "QuipuBotDeps",
    "audit_quipubot_response",
    "build_message_history",
    "build_quipubot_system_prompt",
    "create_quipubot",
    "resolve_default_model_name",
    "resolve_quipubot_model",
    "resolve_template_slots",
    "stream_quipubot_events",
    "verify_entity_number_binding",
    "verify_epistemic_safety",
    "verify_response_numbers",
]
