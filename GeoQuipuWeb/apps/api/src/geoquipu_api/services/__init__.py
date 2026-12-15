"""Capa única de servicios de dominio compartida por REST, QuipuBot y MCP [SPEC-03]."""

from geoquipu_api.services.analysis_service import (
    get_job_status,
    run_classic_analysis_async,
    run_classic_analysis_sync,
    run_spatial_analysis_async,
    run_spatial_analysis_sync,
)
from geoquipu_api.services.catalog_service import (
    get_methodology_note,
    get_metric_detail,
    list_datasets,
    list_metrics,
    search_semantic_catalog,
)
from geoquipu_api.services.decision_service import (
    benchmark_territory,
    build_decision_brief,
    rank_territories,
)
from geoquipu_api.services.indicator_service import (
    execute_safe_sql,
    fetch_official_aggregate_series,
    query_indicator,
    query_indicator_http_payload,
    try_get_cached_indicator_http_payload,
)
from geoquipu_api.services.intercensal_service import compare_intercensal
from geoquipu_api.services.territory_service import (
    get_territory_profile,
    resolve_territory,
    try_get_cached_territory_profile,
)

__all__ = [
    "benchmark_territory",
    "build_decision_brief",
    "compare_intercensal",
    "execute_safe_sql",
    "fetch_official_aggregate_series",
    "get_job_status",
    "get_methodology_note",
    "get_metric_detail",
    "get_territory_profile",
    "list_datasets",
    "list_metrics",
    "query_indicator",
    "query_indicator_http_payload",
    "rank_territories",
    "resolve_territory",
    "run_classic_analysis_async",
    "run_classic_analysis_sync",
    "run_spatial_analysis_async",
    "run_spatial_analysis_sync",
    "search_semantic_catalog",
    "try_get_cached_indicator_http_payload",
    "try_get_cached_territory_profile",
]
