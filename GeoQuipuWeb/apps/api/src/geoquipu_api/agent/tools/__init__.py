"""Paquete modular de herramientas tipadas de QuipuBot [SPEC-03 §5]."""

from __future__ import annotations

from geoquipu_api.agent.tools.analytics import (
    tool_emit_ui_action,
    tool_execute_safe_sql,
    tool_run_classic_analysis,
    tool_run_spatial_analysis,
)
from geoquipu_api.agent.tools.context import QuipuBotDeps
from geoquipu_api.agent.tools.decision import (
    tool_benchmark_territory,
    tool_build_decision_brief,
    tool_rank_territories,
)
from geoquipu_api.agent.tools.queries import (
    tool_compare_intercensal,
    tool_query_certified_metric,
)
from geoquipu_api.agent.tools.territory import (
    tool_get_methodology_note,
    tool_resolve_territory,
    tool_search_semantic_catalog,
)

__all__ = [
    "QuipuBotDeps",
    "tool_benchmark_territory",
    "tool_build_decision_brief",
    "tool_compare_intercensal",
    "tool_emit_ui_action",
    "tool_execute_safe_sql",
    "tool_get_methodology_note",
    "tool_query_certified_metric",
    "tool_rank_territories",
    "tool_resolve_territory",
    "tool_run_classic_analysis",
    "tool_run_spatial_analysis",
    "tool_search_semantic_catalog",
]
