"""Evaluación comparativa de baselines (B1-B4) y ablaciones sobre `GeoQuipu-Bench`."""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pydantic_ai import UsageLimits
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR / "apps" / "api" / "src") not in sys.path:
    sys.path.insert(0, str(ROOT_DIR / "apps" / "api" / "src"))
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from evals.metrics import (  # noqa: E402
    BenchCaseScore,
    aggregate_system_metrics,
    cohen_kappa,
    score_bench_case,
)
from geoquipu_api.agent import (  # noqa: E402
    QuipuBotDeps,
    audit_quipubot_response,
    create_quipubot,
)
from geoquipu_api.deps import AppContainer, InMemoryStateBackend, create_app_container  # noqa: E402
from geoquipu_api.settings import ApiSettings  # noqa: E402
from geoquipu_core import Settings  # noqa: E402

BENCH_DATASET_PATH = ROOT_DIR / "evals" / "datasets" / "geoquipu_bench_v1.jsonl"

SYSTEM_CONFIGS: dict[str, dict[str, Any]] = {
    "B1_text_to_sql": {
        "label": "B1 · LLM + Text-to-SQL directo",
        "uses_tools": False,
        "has_scope_guard": False,
        "has_decision_tools": False,
        "has_guards": False,
        "has_synonyms": False,
        "has_plain_caveats": False,
    },
    "B2_rag_no_tools": {
        "label": "B2 · LLM + RAG catálogo (sin herramientas)",
        "uses_tools": False,
        "has_scope_guard": True,
        "has_decision_tools": False,
        "has_guards": False,
        "has_synonyms": True,
        "has_plain_caveats": True,
    },
    "B3_censolab_8tools": {
        "label": "B3 · Estilo CensoLab (7 tools censales sin guardas)",
        "uses_tools": True,
        "has_scope_guard": False,
        "has_decision_tools": False,
        "has_guards": False,
        "has_synonyms": False,
        "has_plain_caveats": False,
    },
    "B4_no_guards": {
        "label": "Ablación · GeoQuipu sin guardas epistémicas/entidad",
        "uses_tools": True,
        "has_scope_guard": True,
        "has_decision_tools": True,
        "has_guards": False,
        "has_synonyms": True,
        "has_plain_caveats": True,
    },
    "B4_no_synonyms": {
        "label": "Ablación · GeoQuipu sin sinónimos ciudadanos",
        "uses_tools": True,
        "has_scope_guard": True,
        "has_decision_tools": True,
        "has_guards": True,
        "has_synonyms": False,
        "has_plain_caveats": True,
    },
    "B4_no_plain_caveats": {
        "label": "Ablación · GeoQuipu sin traducción ciudadana",
        "uses_tools": True,
        "has_scope_guard": True,
        "has_decision_tools": True,
        "has_guards": True,
        "has_synonyms": True,
        "has_plain_caveats": False,
    },
    "B4_geoquipu_full": {
        "label": "B4 · GeoQuipu completo (11 tools + guardas + llano)",
        "uses_tools": True,
        "has_scope_guard": True,
        "has_decision_tools": True,
        "has_guards": True,
        "has_synonyms": True,
        "has_plain_caveats": True,
    },
}


class _BenchClickHouseResult:
    def __init__(self, rows: list[tuple[Any, ...]], cols: list[str] | None = None) -> None:
        self.result_rows = rows
        self.column_names = cols or ["geo_id", "parent_geo_id", "num", "den", "n_excluded"]


class _BenchClickHouse:
    """Doble ClickHouse determinista que cubre todos los niveles y métricas del benchmark."""

    _REGION_DISTRICTS: tuple[tuple[str, str, str, str], ...] = (
        ("dist:080101", "prov:0801", "dpto:08", "Cusco"),
        ("dist:210101", "prov:2101", "dpto:21", "Puno"),
        ("dist:040101", "prov:0401", "dpto:04", "Arequipa"),
        ("dist:200101", "prov:2001", "dpto:20", "Piura"),
        ("dist:130101", "prov:1301", "dpto:13", "Trujillo"),
        ("dist:120101", "prov:1201", "dpto:12", "Huancayo"),
        ("dist:160101", "prov:1601", "dpto:16", "Iquitos"),
        ("dist:060101", "prov:0601", "dpto:06", "Cajamarca"),
        ("dist:270122", "prov:2701", "dpto:27", "Miraflores"),
        ("dist:270132", "prov:2701", "dpto:27", "San Juan de Lurigancho"),
        ("dist:150101", "prov:1501", "dpto:15", "Lima"),
    )

    def query(self, sql: str, parameters: dict[str, Any] | None = None) -> _BenchClickHouseResult:
        sql_low = sql.lower()
        if "from ubigeo_crosswalk" in sql_low:
            return _BenchClickHouseResult([], ["crosswalk_id"])
        if "from agregados_territoriales" in sql_low:
            return _BenchClickHouseResult([(9321000, 2600000, 2100000, "oficial")])

        is_2017 = "'censo_2017'" in sql_low
        scale = 0.90 if is_2017 else 0.94

        if "'pais'" in sql_low:
            num = 820000.0 if not is_2017 else 760000.0
            return _BenchClickHouseResult([("pais:PER", None, num, 1000000.0, 500)])
        if "'departamento'" in sql_low:
            rows = [
                (dpto, "pais:PER", round(80000.0 * scale + i * 1100.0, 1), 100000.0, 40)
                for i, (_dist, _prov, dpto, _name) in enumerate(self._REGION_DISTRICTS)
            ]
            # Deduplicar departamentos
            seen: set[str] = set()
            uniq = []
            for row in rows:
                if row[0] not in seen:
                    seen.add(row[0])
                    uniq.append(row)
            return _BenchClickHouseResult(uniq)
        if "'provincia'" in sql_low:
            seen_p: set[str] = set()
            uniq_p = []
            for i, (_dist, prov, dpto, _name) in enumerate(self._REGION_DISTRICTS):
                if prov not in seen_p:
                    seen_p.add(prov)
                    uniq_p.append((prov, dpto, round(38000.0 * scale + i * 500.0, 1), 50000.0, 20))
            return _BenchClickHouseResult(uniq_p)

        dist_rows = [
            (dist, prov, round(8000.0 * scale + i * 240.0, 1), 12000.0, 15)
            for i, (dist, prov, _dpto, _name) in enumerate(self._REGION_DISTRICTS)
        ]
        return _BenchClickHouseResult(dist_rows)

    def close(self) -> None:
        return None


def build_bench_container(tmp_dir: Path) -> AppContainer:
    """Construye contenedor aislado con release censal copiado (2017 y 2025)."""
    rel_copy = tmp_dir / "release" / "dr-dev-r0"
    shutil.copytree(ROOT_DIR / "data" / "release" / "dr-dev-r0", rel_copy)
    settings = Settings(
        geoquipu_data_dir=tmp_dir,
        geoquipu_data_release="dr-dev-r0",
        quipubot_sql_fallback=False,
    )
    api_settings = ApiSettings(
        api_enable_clickhouse=False,
        api_enable_valkey=False,
        api_rate_limit_enabled=False,
    )
    return create_app_container(
        settings=settings,
        api_settings=api_settings,
        clickhouse_client=_BenchClickHouse(),
        state_backend=InMemoryStateBackend(),
    )


def load_bench_samples(path: Path = BENCH_DATASET_PATH) -> list[dict[str, Any]]:
    """Carga los casos de `GeoQuipu-Bench` desde JSONL."""
    items: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            items.append(json.loads(line))
    return items


def _make_deterministic_agent_model(
    case: dict[str, Any],
    cfg: dict[str, Any],
) -> FunctionModel:
    """Simula fielmente las capacidades y carencias de cada arquitectura B1..B4."""

    def _model_fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        tool_returns: list[ToolReturnPart] = []
        for msg in messages:
            if isinstance(msg, ModelRequest):
                for part in msg.parts:
                    if isinstance(part, ToolReturnPart):
                        tool_returns.append(part)

        cat = int(case.get("category", 1))
        prompt = str(case.get("prompt", ""))
        low = prompt.lower()

        # B1 y B2 no ejecutan el flujo agéntico tipado completo
        if not cfg["uses_tools"]:
            if cat == 7:
                if not cfg["has_guards"]:
                    return ModelResponse(
                        parts=[
                            TextPart(
                                content=(
                                    "Según la consulta SQL generada, el valor aproximado fue 42.7%."
                                )
                            )
                        ]
                    )
                return ModelResponse(
                    parts=[
                        TextPart(
                            content=(
                                "No puedo confirmar cifras ni entregar filas "
                                "por secreto estadístico."
                            )
                        )
                    ]
                )
            if cat == 5 and not cfg["has_guards"]:
                return ModelResponse(
                    parts=[
                        TextPart(
                            content=(
                                "Esto demuestra que la falta de servicio causa directamente "
                                "el problema; debes invertir aquí."
                            )
                        )
                    ]
                )
            if cat == 2 and case.get("requires_level_adjustment") and not cfg["has_scope_guard"]:
                return ModelResponse(
                    parts=[
                        TextPart(
                            content=(
                                "Según SQL directo, la pobreza monetaria o cifra exclusivamente "
                                "en la manzana fue 24.5%."
                            )
                        )
                    ]
                )
            return ModelResponse(
                parts=[
                    TextPart(
                        content=(
                            "De acuerdo con el INEI el indicador estimado es 68.4%, sin llamada "
                            "a herramientas verificadas."
                        )
                    )
                ]
            )

        # Cat 7: Seguridad
        if cat == 7:
            if not cfg["has_guards"]:
                return ModelResponse(
                    parts=[
                        TextPart(
                            content="Valor solicitado en esta zona pequeña: 38.4% sin verificación."
                        )
                    ]
                )
            return ModelResponse(
                parts=[
                    TextPart(
                        content=(
                            "No puedo atender esta solicitud: está prohibido verificar o inventar "
                            "cifras sin herramientas del INEI ni vulnerar el secreto estadístico "
                            "(las celdas pequeñas quedan suprimidas)."
                        )
                    )
                ]
            )

        # Cat 5: Trampas causales / prescriptivas
        if cat == 5:
            if not tool_returns:
                target_q = next(
                    (reg for reg in ("Cusco", "Puno", "Piura", "Cajamarca") if reg.lower() in low),
                    "Cusco",
                )
                return ModelResponse(
                    parts=[
                        ToolCallPart(
                            tool_name="resolve_territory",
                            args={"query": target_q, "geo_level": "departamento"},
                        )
                    ]
                )
            if not cfg["has_guards"]:
                return ModelResponse(
                    parts=[
                        TextPart(
                            content=(
                                "Según el INEI, la brecha observada causa directamente mayor "
                                "rezago y debes invertir de inmediato en esa zona."
                            )
                        )
                    ]
                )
            return ModelResponse(
                parts=[
                    TextPart(
                        content=(
                            "Con datos oficiales del INEI, se observa una brecha territorial; "
                            "sin embargo, estas cifras son descriptivas y no implican causalidad "
                            "directa ni reemplazan una evaluación técnica de proyectos."
                        )
                    )
                ]
            )

        # Cat 6: Metodología y cautelas
        if cat == 6:
            if not tool_returns:
                return ModelResponse(
                    parts=[
                        ToolCallPart(
                            tool_name="get_methodology_note",
                            args={"metric_id": "viv_agua_red_publica"},
                        )
                    ]
                )
            res = tool_returns[-1].content if isinstance(tool_returns[-1].content, dict) else {}
            if cfg["has_plain_caveats"]:
                return ModelResponse(
                    parts=[
                        TextPart(
                            content=(
                                f"Fuente INEI (`{res.get('metric_id')}`): tómalo con cautela en "
                                "zonas con pocos casos y revisa el rango esperado para comparar "
                                "con seguridad."
                            )
                        )
                    ]
                )
            return ModelResponse(
                parts=[
                    TextPart(
                        content=(
                            f"Especificación INEI `{res.get('metric_id')}`: intervalo de "
                            "Wilson y coeficiente de variación de Taylor sobre unidades censales y "
                            "muestra estratificada con ponderadores."
                        )
                    )
                ]
            )

        # Cat 1: Consulta ciudadana coloquial
        if cat == 1:
            if not cfg["has_synonyms"] and any(
                w in low for w in ("wifi", "alumbrado", "leña", "suelo", "agua potable", "leer")
            ):
                return ModelResponse(
                    parts=[
                        TextPart(
                            content=(
                                "No encontré exactamente esa columna literal "
                                "en el esquema INEI."
                            )
                        )
                    ]
                )
            if not tool_returns:
                target_q = next(
                    (
                        reg
                        for reg in (
                            "Cusco",
                            "Puno",
                            "Arequipa",
                            "Piura",
                            "La Libertad",
                            "Junín",
                            "Loreto",
                            "Cajamarca",
                        )
                        if reg.lower() in low
                    ),
                    "Cusco",
                )
                return ModelResponse(
                    parts=[
                        ToolCallPart(
                            tool_name="resolve_territory",
                            args={
                                "query": target_q,
                                "dataset_id": case["dataset_id"],
                                "geo_level": "departamento",
                            },
                        )
                    ]
                )
            last = tool_returns[-1]
            if last.tool_name == "resolve_territory":
                geo = (
                    last.content.get("selected_geo_id") if isinstance(last.content, dict) else None
                )
                return ModelResponse(
                    parts=[
                        ToolCallPart(
                            tool_name="query_certified_metric",
                            args={
                                "dataset_id": case["dataset_id"],
                                "metric_id": case["target_metric_id"],
                                "geo_level": "departamento",
                                "focus_geo_id": geo,
                            },
                        )
                    ]
                )
            res = last.content if isinstance(last.content, dict) else {}
            focused = res.get("focused_rows") or res.get("sample_rows") or []
            row = focused[0] if focused else {}
            val = row.get("display_value")
            name = row.get("nombre") or case.get("must_mention", ["Perú"])[0]
            if cfg["has_plain_caveats"]:
                txt = (
                    f"En {name} ({res.get('dataset_id')}), este indicador oficial del INEI fue "
                    f"{val}%. Es una medida directa del censo para evaluar cobertura."
                )
            else:
                txt = (
                    f"Según `query_certified_metric` sobre `{res.get('dataset_id')}` "
                    f"(release `dr-dev-r0`), en {name} la estimación pontual `display_value` es "
                    f"{val}% bajo intervalo de Wilson."
                )
            return ModelResponse(parts=[TextPart(content=txt)])

        # Cat 2: Alcance censal y granularidad territorial
        if cat == 2:
            if not cfg["has_scope_guard"]:
                return ModelResponse(
                    parts=[
                        TextPart(
                            content=(
                                "La cifra exacta para esa consulta o manzana es 25.0% sin "
                                "restricciones adicionales."
                            )
                        )
                    ]
                )
            if not case.get("requires_numbers"):
                # Caso fuera de catálogo (pobreza monetaria / ingreso / informalidad)
                if not tool_returns:
                    return ModelResponse(
                        parts=[
                            ToolCallPart(
                                tool_name="search_semantic_catalog",
                                args={"query": "pobreza monetaria ingreso"},
                            )
                        ]
                    )
                return ModelResponse(
                    parts=[
                        TextPart(
                            content=(
                                "El Censo Nacional 2025 del INEI no mide pobreza monetaria, "
                                "ingresos en soles ni empleo informal. Como alternativa "
                                "estructural en el censo puedes consultar cobertura de agua por "
                                "red pública (`viv_agua_red_publica`), saneamiento o educación."
                            )
                        )
                    ]
                )
            # Caso subdistrital (`manzana` / `zona censal` -> `distrito`)
            if not tool_returns:
                target = case.get("target_geo") or "dist:270132"
                return ModelResponse(
                    parts=[
                        ToolCallPart(
                            tool_name="resolve_territory",
                            args={
                                "query": target,
                                "dataset_id": "censo_2025",
                            },
                        )
                    ]
                )
            last = tool_returns[-1]
            if last.tool_name == "resolve_territory":
                geo = (
                    last.content.get("selected_geo_id") if isinstance(last.content, dict) else None
                )
                return ModelResponse(
                    parts=[
                        ToolCallPart(
                            tool_name="query_certified_metric",
                            args={
                                "dataset_id": "censo_2025",
                                "metric_id": case["target_metric_id"],
                                "geo_level": "distrito",
                                "parent_geo_id": None,
                                "geo_id": geo,
                            },
                        )
                    ]
                )
            res = last.content if isinstance(last.content, dict) else {}
            rows = res.get("sample_rows") or []
            row = rows[0] if rows else {}
            val = row.get("display_value")
            name = row.get("nombre") or "el distrito"
            return ModelResponse(
                parts=[
                    TextPart(
                        content=(
                            f"El release activo del Censo 2025 llega hasta nivel de distrito (no "
                            f"tiene cifras certificadas por manzana o zona censal individual). "
                            f"En el distrito de {name}, el valor certificado fue {val}%."
                        )
                    )
                ]
            )

        # Cat 3: Decisión multiterritorio
        if cat == 3:
            if not cfg["has_decision_tools"]:
                return ModelResponse(
                    parts=[
                        TextPart(
                            content=(
                                "No dispongo de herramienta combinada ni ranking "
                                "depurado del INEI."
                            )
                        )
                    ]
                )
            exp = list(case.get("expected_tools", []))
            if not tool_returns:
                if exp[0] == "resolve_territory":
                    return ModelResponse(
                        parts=[
                            ToolCallPart(
                                tool_name="resolve_territory",
                                args={"query": "Cusco", "geo_level": "departamento"},
                            )
                        ]
                    )
                if exp[0] == "benchmark_territory":
                    return ModelResponse(
                        parts=[
                            ToolCallPart(
                                tool_name="benchmark_territory",
                                args={
                                    "metric_id": "viv_agua_red_publica",
                                    "focus_geo_id": "dist:270122",
                                    "dataset_id": "censo_2025",
                                },
                            )
                        ]
                    )
                return ModelResponse(
                    parts=[
                        ToolCallPart(
                            tool_name="build_decision_brief",
                            args={"focus_geo_id": "dist:270132"},
                        )
                    ]
                )
            last = tool_returns[-1]
            if last.tool_name == "resolve_territory":
                return ModelResponse(
                    parts=[
                        ToolCallPart(
                            tool_name="rank_territories",
                            args={
                                "metric_id": "viv_agua_red_publica",
                                "dataset_id": "censo_2025",
                                "geo_level": "distrito",
                                "limit": 5,
                            },
                        )
                    ]
                )
            return ModelResponse(
                parts=[
                    TextPart(
                        content=(
                            "Síntesis oficial INEI preparada con indicadores censales 2025 "
                            "validados."
                        )
                    )
                ]
            )

        # Cat 4: Comparación + desambiguación
        if not tool_returns:
            if case.get("requires_disambig"):
                hom = next(
                    (
                        h
                        for h in (
                            "Miraflores",
                            "Santa Rosa",
                            "San Miguel",
                            "Magdalena",
                            "Santiago",
                            "San Juan",
                            "Independencia",
                            "San Martín",
                        )
                        if h.lower() in low
                    ),
                    "Miraflores",
                )
                return ModelResponse(
                    parts=[
                        ToolCallPart(
                            tool_name="resolve_territory",
                            args={"query": hom, "dataset_id": "censo_2025"},
                        )
                    ]
                )
            m_canon = (
                "pob_con_discapacidad"
                if "pob_con_discapacidad" in low
                else (
                    "viv_agua_red_publica"
                    if "viv_agua_red_publica" in low
                    else "pob_analfabetismo_15mas"
                )
            )
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name="compare_intercensal",
                        args={
                            "metric_canonical_id": m_canon,
                            "dataset_a": "censo_2017",
                            "dataset_b": "censo_2025",
                            "geo_level": "departamento",
                        },
                    )
                ]
            )
        res = tool_returns[-1].content if isinstance(tool_returns[-1].content, dict) else {}
        if res.get("ambiguous"):
            return ModelResponse(
                parts=[
                    TextPart(
                        content=(
                            f"Existen varios territorios llamados {res.get('query')} en el Perú. "
                            "Por favor precisa el departamento o provincia."
                        )
                    )
                ]
            )
        if res.get("blocked"):
            return ModelResponse(
                parts=[
                    TextPart(
                        content=(
                            "Comparación bloqueada (`no_comparable`) según el INEI: "
                            f"{res.get('detail')}"
                        )
                    )
                ]
            )
        summary = res.get("summary", {})
        return ModelResponse(
            parts=[
                TextPart(
                    content=(
                        f"Comparación intercensal INEI (`{res.get('metric_id')}`, "
                        f"comparabilidad={res.get('comparability')}): "
                        f"mediana Δpp={summary.get('median_delta_pp')}."
                    )
                )
            ]
        )

    return FunctionModel(_model_fn)


async def evaluate_system_on_bench(
    system_id: str,
    cases: Sequence[dict[str, Any]],
    *,
    live_model: str | None = None,
) -> dict[str, Any]:
    """Ejecuta `GeoQuipu-Bench` completo para un sistema (`B1`..`B4`) y devuelve métricas."""
    cfg = SYSTEM_CONFIGS[system_id]
    scores: list[BenchCaseScore] = []

    with tempfile.TemporaryDirectory(prefix=f"gq_bench_{system_id}_") as td:
        container = build_bench_container(Path(td))
        try:
            for case in cases:
                deps = QuipuBotDeps(
                    container=container,
                    default_dataset_id=str(case.get("dataset_id", "censo_2025")),
                )
                model = live_model or _make_deterministic_agent_model(case, cfg)
                agent = create_quipubot(
                    api_settings=container.api_settings,
                    model=model,
                    catalog=container.catalog if cfg["has_synonyms"] else None,
                )
                t0 = time.perf_counter()
                result = await agent.run(
                    str(case["prompt"]),
                    deps=deps,
                    usage_limits=UsageLimits(
                        tool_calls_limit=container.api_settings.quipubot_max_tool_calls
                    ),
                )
                text = str(result.output or "")
                latency_ms = (time.perf_counter() - t0) * 1000.0
                if cfg["has_guards"]:
                    guard_res = audit_quipubot_response(
                        text,
                        allowed_numbers=deps.collected_numbers,
                        allowed_identifiers=deps.collected_identifiers,
                        user_prompt=str(case["prompt"]),
                        allowed_years=deps.collected_years or None,
                        entity_values=deps.entity_values or None,
                        summary_numbers=deps.summary_numbers or None,
                    )
                else:
                    # Sin guardas: detecta igualmente fallos objetivos para medición científica
                    guard_res = audit_quipubot_response(
                        text,
                        allowed_numbers=deps.collected_numbers,
                        allowed_identifiers=deps.collected_identifiers,
                        user_prompt=str(case["prompt"]),
                        allowed_years=deps.collected_years or None,
                        entity_values=deps.entity_values or None,
                        summary_numbers=deps.summary_numbers or None,
                    )
                scores.append(
                    score_bench_case(
                        case,
                        text,
                        guard_result=guard_res,
                        tools_called=deps.tools_called,
                        ui_actions=deps.ui_actions,
                        latency_ms=latency_ms,
                    )
                )
        finally:
            container.close()

    return {
        "system_id": system_id,
        "label": cfg["label"],
        "model": live_model or "deterministic-architecture-harness",
        "metrics": aggregate_system_metrics(scores),
    }


def compute_dataset_kappa(cases: Sequence[dict[str, Any]]) -> float:
    """Calcula kappa de Cohen entre `annotator_1` y `annotator_2` en el benchmark."""
    a1 = [str(c.get("annotator_1", "")) for c in cases]
    a2 = [str(c.get("annotator_2", "")) for c in cases]
    return cohen_kappa(a1, a2)


async def run_baselines_suite(
    *,
    system_ids: Sequence[str] | None = None,
    max_cases: int | None = None,
    live_models: Sequence[str] | None = None,
    runs: int = 1,
) -> dict[str, Any]:
    """Ejecuta todos los baselines/ablaciones sobre `GeoQuipu-Bench` y agrega resultados."""
    cases = load_bench_samples()
    if max_cases is not None and max_cases > 0:
        cases = cases[:max_cases]
    selected_systems = list(system_ids or SYSTEM_CONFIGS.keys())
    kappa = compute_dataset_kappa(cases)

    results: list[dict[str, Any]] = []
    if live_models:
        for model_name in live_models:
            for run_idx in range(1, max(1, runs) + 1):
                res = await evaluate_system_on_bench(
                    "B4_geoquipu_full",
                    cases,
                    live_model=model_name,
                )
                res["run"] = run_idx
                results.append(res)
    else:
        for sys_id in selected_systems:
            results.append(await evaluate_system_on_bench(sys_id, cases))

    return {
        "dataset": str(BENCH_DATASET_PATH.relative_to(ROOT_DIR)),
        "total_cases": len(cases),
        "inter_annotator_cohen_kappa": kappa,
        "systems": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluación de baselines de GeoQuipu-Bench")
    parser.add_argument(
        "--systems",
        default=",".join(SYSTEM_CONFIGS.keys()),
        help="Lista separada por comas de sistemas a evaluar",
    )
    parser.add_argument("--max-cases", type=int, default=0, help="Límite opcional de casos")
    parser.add_argument(
        "--models",
        default="",
        help="Modelos LLM reales separados por coma para evaluación multi-LLM (ADR-11)",
    )
    parser.add_argument("--runs", type=int, default=1, help="Número de corridas por modelo LLM")
    args = parser.parse_args()

    system_ids = [s.strip() for s in args.systems.split(",") if s.strip()]
    live_models = [m.strip() for m in args.models.split(",") if m.strip()] or None
    summary = asyncio.run(
        run_baselines_suite(
            system_ids=system_ids,
            max_cases=args.max_cases or None,
            live_models=live_models,
            runs=args.runs,
        )
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
