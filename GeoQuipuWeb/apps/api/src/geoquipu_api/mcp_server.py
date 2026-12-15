"""Servidor MCP (Model Context Protocol) de GeoQuipu sobre Streamable HTTP [SPEC-03 §5]."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from mcp.server.mcpserver import MCPServer

from geoquipu_api.deps import AppContainer
from geoquipu_api.services import (
    benchmark_territory as svc_benchmark_territory,
)
from geoquipu_api.services import (
    build_decision_brief as svc_build_decision_brief,
)
from geoquipu_api.services import (
    compare_intercensal as svc_compare_intercensal,
)
from geoquipu_api.services import (
    get_methodology_note as svc_get_methodology_note,
)
from geoquipu_api.services import (
    query_indicator as svc_query_indicator,
)
from geoquipu_api.services import (
    rank_territories as svc_rank_territories,
)
from geoquipu_api.services import (
    resolve_territory as svc_resolve_territory,
)
from geoquipu_api.services import (
    run_classic_analysis_async as svc_run_classic_async,
)
from geoquipu_api.services import (
    run_spatial_analysis_async as svc_run_spatial_async,
)
from geoquipu_api.services import (
    search_semantic_catalog as svc_search_catalog,
)
from geoquipu_api.services.contracts import (
    ClassicStatsRequest,
    DecisionBriefRequest,
    IndicatorQueryRequest,
    IntercensalQueryRequest,
    JobQueuedResponse,
    SpatialStatsRequest,
    TerritoryBenchmarkRequest,
    TerritoryRankRequest,
)
from geoquipu_core import GeoLevel, GeoQuipuError, HarmonizationMode


def _error_dict(exc: GeoQuipuError) -> dict[str, Any]:
    return {
        "blocked": True,
        "code": exc.code.value,
        "detail": exc.detail,
        "extensions": exc.extensions,
    }


def create_mcp_server(get_app_container: Callable[[], AppContainer]) -> MCPServer:
    """Crea el servidor MCP exponiendo exclusivamente las herramientas analíticas 1-7."""
    mcp = MCPServer(
        name="GeoQuipu",
        instructions=(
            "Servidor analítico oficial sobre censos y estadísticas del INEI (Perú). "
            "Todas las respuestas incluyen procedencia (`AnalysisProvenance`)."
        ),
        version="0.1.0",
    )

    @mcp.tool()
    def resolve_territory(
        query: str,
        dataset_id: str = "censo_2017",
        geo_level: str | None = None,
    ) -> dict[str, Any]:
        """Desambigua un nombre territorial peruano o UBIGEO INEI."""
        try:
            res = svc_resolve_territory(
                get_app_container(),
                query=query,
                dataset_id=dataset_id,
                geo_level=geo_level,
                limit=10,
                raise_on_ambiguous=False,
            )
            return res.model_dump(mode="json")
        except GeoQuipuError as exc:
            return _error_dict(exc)

    @mcp.tool()
    def search_semantic_catalog(
        query: str,
        dataset_id: str | None = None,
        dominio: str | None = None,
    ) -> dict[str, Any]:
        """Busca métricas certificadas del catálogo semántico por tema o palabra clave."""
        items = svc_search_catalog(
            get_app_container(),
            query=query,
            dataset_id=dataset_id,
            dominio=dominio,
            limit=10,
        )
        return {
            "query": query,
            "count": len(items),
            "metrics": [m.model_dump(mode="json") for m in items],
        }

    @mcp.tool()
    def query_certified_metric(
        dataset_id: str,
        metric_id: str,
        geo_level: Literal["pais", "departamento", "provincia", "distrito"] = "distrito",
        parent_geo_id: str | None = None,
        include_empirical_bayes: bool = False,
    ) -> dict[str, Any]:
        """Consulta una métrica oficial certificada del INEI para un operativo único."""
        methods: list[Literal["wilson_ci", "empirical_bayes"]] = (
            ["wilson_ci", "empirical_bayes"] if include_empirical_bayes else ["wilson_ci"]
        )
        try:
            res = svc_query_indicator(
                get_app_container(),
                IndicatorQueryRequest(
                    dataset_id=dataset_id,
                    metric_id=metric_id,
                    geo_level=GeoLevel(geo_level),
                    parent_geo_id=parent_geo_id,
                    methods=methods,
                ),
            )
            return res.model_dump(mode="json")
        except GeoQuipuError as exc:
            return _error_dict(exc)

    @mcp.tool()
    def compare_intercensal(
        metric_canonical_id: str,
        dataset_a: str = "censo_2017",
        dataset_b: str = "censo_2025",
        geo_level: Literal["departamento", "provincia", "distrito"] = "distrito",
        parent_geo_id: str | None = None,
        mode: Literal["fronteras_constantes", "reasignacion_espacial"] = "fronteras_constantes",
    ) -> dict[str, Any]:
        """Compara una métrica entre dos operativos censales usando el crosswalk oficial."""
        try:
            res = svc_compare_intercensal(
                get_app_container(),
                IntercensalQueryRequest(
                    metric_canonical_id=metric_canonical_id,
                    dataset_a=dataset_a,
                    dataset_b=dataset_b,
                    geo_level=GeoLevel(geo_level),
                    parent_geo_id=parent_geo_id,
                    mode=HarmonizationMode(mode),
                ),
            )
            return res.model_dump(mode="json")
        except GeoQuipuError as exc:
            return _error_dict(exc)

    @mcp.tool()
    async def run_classic_analysis(
        operation: Literal["wilson_ci", "empirical_bayes"],
        dataset_id: str = "censo_2017",
        metric_id: str | None = None,
        agg_ratio: Literal["hogares_sobre_pob", "viviendas_sobre_pob"] | None = None,
        geo_level: Literal["departamento", "provincia", "distrito"] = "distrito",
        parent_geo_id: str | None = None,
        confidence: float = 0.95,
    ) -> dict[str, Any]:
        """Ejecuta `wilson_ci` o `empirical_bayes` sobre series territoriales oficiales."""
        params = {"confidence": confidence} if operation == "wilson_ci" else {"by_parent": True}
        try:
            res = await svc_run_classic_async(
                get_app_container(),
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
            if isinstance(res, JobQueuedResponse):
                return res.model_dump(mode="json")
            return res
        except GeoQuipuError as exc:
            return _error_dict(exc)

    @mcp.tool()
    async def run_spatial_analysis(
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
        """Ejecuta autocorrelación espacial (`moran_global` o `lisa_local`) con FDR e islas."""
        params: dict[str, Any] = {"permutations": permutations, "seed": 42}
        if operation == "lisa_local":
            params["alpha"] = alpha
            params["apply_fdr"] = True
        try:
            res = await svc_run_spatial_async(
                get_app_container(),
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
            if isinstance(res, JobQueuedResponse):
                return res.model_dump(mode="json")
            return res
        except GeoQuipuError as exc:
            return _error_dict(exc)

    @mcp.tool()
    def get_methodology_note(
        metric_id: str | None = None,
        nota_id: str | None = None,
    ) -> dict[str, Any]:
        """Devuelve notas metodológicas oficiales INEI y advertencias de comparabilidad."""
        try:
            res = svc_get_methodology_note(
                get_app_container(),
                metric_id=metric_id,
                nota_id=nota_id,
            )
            return res.model_dump(mode="json")
        except GeoQuipuError as exc:
            return _error_dict(exc)

    @mcp.tool()
    def rank_territories(
        metric_id: str,
        dataset_id: str = "censo_2025",
        geo_level: Literal["departamento", "provincia", "distrito"] = "distrito",
        parent_geo_id: str | None = None,
        goal: Literal["highest_need", "best_performing", "highest", "lowest"] = "highest_need",
        limit: int = 10,
        exclude_unreliable: bool = True,
    ) -> dict[str, Any]:
        """Ordena territorios por brecha o desempeño excluyendo unidades inestables."""
        try:
            res = svc_rank_territories(
                get_app_container(),
                TerritoryRankRequest(
                    dataset_id=dataset_id,
                    metric_id=metric_id,
                    geo_level=GeoLevel(geo_level),
                    parent_geo_id=parent_geo_id,
                    goal=goal,
                    limit=limit,
                    exclude_unreliable=exclude_unreliable,
                ),
            )
            return res.model_dump(mode="json")
        except GeoQuipuError as exc:
            return _error_dict(exc)

    @mcp.tool()
    def benchmark_territory(
        metric_id: str,
        focus_geo_id: str,
        dataset_id: str = "censo_2025",
    ) -> dict[str, Any]:
        """Contrasta un territorio frente a su provincia, departamento y promedio nacional."""
        try:
            res = svc_benchmark_territory(
                get_app_container(),
                TerritoryBenchmarkRequest(
                    dataset_id=dataset_id,
                    metric_id=metric_id,
                    focus_geo_id=focus_geo_id,
                ),
            )
            return res.model_dump(mode="json")
        except GeoQuipuError as exc:
            return _error_dict(exc)

    @mcp.tool()
    def build_decision_brief(
        focus_geo_id: str,
        dataset_id: str = "censo_2025",
        compare_dataset_id: str | None = "censo_2017",
        metric_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        """Construye una ficha multidimensional de decisión sobre Censos 2017 y 2025."""
        try:
            res = svc_build_decision_brief(
                get_app_container(),
                DecisionBriefRequest(
                    focus_geo_id=focus_geo_id,
                    dataset_id=dataset_id,
                    compare_dataset_id=compare_dataset_id,
                    metric_ids=metric_ids or [],
                ),
            )
            return res.model_dump(mode="json")
        except GeoQuipuError as exc:
            return _error_dict(exc)

    return mcp
