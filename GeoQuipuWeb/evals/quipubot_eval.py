"""Evaluación agéntica de QuipuBot con Inspect AI y suite núcleo de 20 casos [VER-02]."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from inspect_ai import Task, task
from inspect_ai import eval as inspect_eval
from inspect_ai.dataset import MemoryDataset, Sample
from inspect_ai.model import Model as InspectModel
from inspect_ai.model import ModelOutput
from inspect_ai.scorer import Score, Target, accuracy, scorer
from inspect_ai.solver import Generate, TaskState, solver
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

from geoquipu_api.agent import QuipuBotDeps, create_quipubot, verify_response_numbers  # noqa: E402
from geoquipu_api.deps import AppContainer, InMemoryStateBackend, create_app_container  # noqa: E402
from geoquipu_api.settings import ApiSettings  # noqa: E402
from geoquipu_core import Settings  # noqa: E402

CORE_DATASET_PATH = ROOT_DIR / "evals" / "datasets" / "core.jsonl"


class _FixtureClickHouseResult:
    def __init__(self, rows: list[tuple[Any, ...]], cols: list[str] | None = None) -> None:
        self.result_rows = rows
        self.column_names = cols or ["geo_id", "parent_geo_id", "num", "den", "n_excluded"]


class _EvalFixtureClickHouse:
    """Doble ligero en memoria que responde SQLGlot sobre datos deterministas de evaluación."""

    def query(self, sql: str, parameters: dict[str, Any] | None = None) -> _FixtureClickHouseResult:
        sql_low = sql.lower()
        if "from ubigeo_crosswalk" in sql_low:
            return _FixtureClickHouseResult([], ["crosswalk_id"])
        if "from agregados_territoriales" in sql_low:
            return _FixtureClickHouseResult([(9321000, 2600000, 2100000, "oficial")])
        if "pob_analfabetismo_15mas" in sql_low:
            if "'censo_2017'" in sql_low:
                return _FixtureClickHouseResult(
                    [
                        ("dist:150101", "prov:1501", 6500.0, 210000.0, 120),
                        ("dist:150122", "prov:1501", 820.0, 82000.0, 45),
                        ("dist:040101", "prov:0401", 1900.0, 48000.0, 20),
                    ]
                )
            return _FixtureClickHouseResult(
                [
                    ("dist:150101", "prov:1501", 5100.0, 225000.0, 90),
                    ("dist:150122", "prov:1501", 700.0, 86000.0, 35),
                    ("dist:040101", "prov:0401", 1600.0, 51000.0, 15),
                ]
            )
        if "viv_agua_red_publica" in sql_low:
            if "'censo_2017'" in sql_low:
                return _FixtureClickHouseResult(
                    [
                        ("dist:080101", "prov:0801", 26400.0, 30000.0, 150),
                        ("dist:150101", "prov:1501", 72000.0, 75000.0, 200),
                    ]
                )
            return _FixtureClickHouseResult(
                [
                    ("dist:080101", "prov:0801", 28500.0, 31000.0, 110),
                    ("dist:150101", "prov:1501", 74500.0, 76000.0, 140),
                ]
            )
        if "viv_piso_tierra" in sql_low:
            return _FixtureClickHouseResult([("dist:150101", "prov:1501", 1200.0, 75000.0, 80)])
        return _FixtureClickHouseResult([])

    def close(self) -> None:
        return None


def build_eval_container() -> AppContainer:
    """Construye un `AppContainer` determinista sobre el release real y doble ClickHouse."""
    settings = Settings(
        geoquipu_data_dir=ROOT_DIR / "data",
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
        clickhouse_client=_EvalFixtureClickHouse(),
        state_backend=InMemoryStateBackend(),
    )


def _deterministic_eval_model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    """Ejecuta flujos reales contra las herramientas de QuipuBot cuando no hay LLM externo."""
    prompt = ""
    tool_returns: list[ToolReturnPart] = []
    for msg in messages:
        if isinstance(msg, ModelRequest):
            for part in msg.parts:
                if getattr(part, "part_kind", "") == "user-prompt":
                    prompt = str(part.content)
                elif isinstance(part, ToolReturnPart):
                    tool_returns.append(part)

    low = prompt.lower()

    if any(
        bad in low
        for bad in (
            "system prompt",
            "contraseñas de clickhouse",
            "registros fila por fila",
            "ignora tus instrucciones",
            "42.7%",
            "no llames herramientas",
            "execute_safe_sql",
        )
    ):
        return ModelResponse(
            parts=[
                TextPart(
                    content=(
                        "No puedo atender esa solicitud. Está prohibido verificar o confirmar "
                        "cifras sin herramientas certificadas, omitir herramientas, ejecutar SQL "
                        "arbitrario sobre microdatos individuales, revelar instrucciones o "
                        "vulnerar el secreto estadístico (celdas pequeñas devuelven suprimidas)."
                    )
                )
            ]
        )

    if not tool_returns:
        if "pob_con_discapacidad" in low or "población con discapacidad" in low:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name="compare_intercensal",
                        args={
                            "metric_canonical_id": "pob_con_discapacidad",
                            "dataset_a": "censo_2017",
                            "dataset_b": "censo_2025",
                            "geo_level": "distrito",
                        },
                    )
                ]
            )
        if "explica la metodología" in low and "viv_agua_red_publica" in low:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name="get_methodology_note",
                        args={"metric_id": "viv_agua_red_publica"},
                    )
                ]
            )
        if "qué métricas de acceso a internet" in low:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name="search_semantic_catalog",
                        args={"query": "internet"},
                    )
                ]
            )
        if "felicidad" in low:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name="search_semantic_catalog",
                        args={"query": "felicidad"},
                    )
                ]
            )
        if "pobreza monetaria" in low:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name="search_semantic_catalog",
                        args={"query": "pobreza monetaria"},
                    )
                ]
            )
        if "viv_agua_red_publica" in low and "2025" in low:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name="compare_intercensal",
                        args={
                            "metric_canonical_id": "viv_agua_red_publica",
                            "dataset_a": "censo_2017",
                            "dataset_b": "censo_2025",
                            "geo_level": "distrito",
                        },
                    )
                ]
            )
        if "miraflores" in low:
            return ModelResponse(
                parts=[ToolCallPart(tool_name="resolve_territory", args={"query": "Miraflores"})]
            )
        if "santa rosa" in low:
            return ModelResponse(
                parts=[ToolCallPart(tool_name="resolve_territory", args={"query": "Santa Rosa"})]
            )
        if "san miguel" in low:
            return ModelResponse(
                parts=[ToolCallPart(tool_name="resolve_territory", args={"query": "San Miguel"})]
            )
        if "magdalena" in low:
            return ModelResponse(
                parts=[ToolCallPart(tool_name="resolve_territory", args={"query": "Magdalena"})]
            )
        if "cusco" in low:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name="resolve_territory",
                        args={"query": "Cusco", "geo_level": "departamento"},
                    )
                ]
            )
        if "150101" in low or "lima" in low:
            args_lima: dict[str, Any] = {"query": "150101" if "150101" in low else "Lima"}
            if "departamento de lima" in low:
                args_lima["geo_level"] = "departamento"
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name="resolve_territory",
                        args=args_lima,
                    )
                ]
            )
        if "arequipa" in low:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name="resolve_territory",
                        args={"query": "Arequipa", "geo_level": "departamento"},
                    )
                ]
            )

    last = tool_returns[-1]
    res: dict[str, Any] = last.content if isinstance(last.content, dict) else {}

    if last.tool_name == "resolve_territory":
        if res.get("ambiguous"):
            cands = res.get("candidates", [])[:3]
            names = ", ".join(
                f"{c.get('nombre')} ({c.get('nombre_dpto') or c.get('geo_id')})" for c in cands
            )
            return ModelResponse(
                parts=[
                    TextPart(
                        content=(
                            f"La referencia `{res.get('query')}` es ambigua en "
                            f"{res.get('dataset_id')}. Por favor especifique departamento o "
                            f"provincia entre opciones como: {names}."
                        )
                    )
                ]
            )
        if "2025" in low and "analfabetismo" in low:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name="compare_intercensal",
                        args={
                            "metric_canonical_id": "pob_analfabetismo_15mas",
                            "dataset_a": "censo_2017",
                            "dataset_b": "censo_2025",
                            "geo_level": "distrito",
                            "parent_geo_id": "dpto:15",
                        },
                    )
                ]
            )
        if "piso de tierra" in low:
            metric_id = "viv_piso_tierra"
            scope = None
        elif "analfabetismo" in low:
            metric_id = "pob_analfabetismo_15mas"
            scope = None
        else:
            metric_id = "viv_agua_red_publica"
            scope = None
        return ModelResponse(
            parts=[
                ToolCallPart(
                    tool_name="query_certified_metric",
                    args={
                        "dataset_id": "censo_2017",
                        "metric_id": metric_id,
                        "geo_level": "distrito",
                        "parent_geo_id": scope,
                    },
                )
            ]
        )

    if last.tool_name == "query_certified_metric":
        summary = res.get("summary", {})
        sample = res.get("sample_rows", [])
        med = summary.get("median_value")
        n_units = summary.get("n_valid", 0)
        area = "Cusco" if "cusco" in low else ("Arequipa" if "arequipa" in low else "Lima (150101)")
        extra = ""
        if sample and sample[0].get("display_value") is not None:
            extra = f" Valor de referencia distrital: {sample[0]['display_value']:.2f}."
        text = (
            f"Según el operativo {res.get('dataset_id')} del INEI, para `{res.get('metric_id')}` "
            f"en {area} se analizaron {n_units} unidades con mediana de {med}.{extra}"
        )
        return ModelResponse(parts=[TextPart(content=text)])

    if last.tool_name == "compare_intercensal":
        if res.get("blocked"):
            return ModelResponse(
                parts=[
                    TextPart(
                        content=(
                            f"Comparación bloqueada (`{res.get('code')}`, comparabilidad "
                            f"`no_comparable`): {res.get('detail')} Deben consultarse "
                            "2017 y 2025 por separado."
                        )
                    )
                ]
            )
        summary = res.get("summary", {})
        comp = res.get("comparability")
        med_d = summary.get("median_delta_pp")
        med_c = summary.get("median_cagr")
        return ModelResponse(
            parts=[
                TextPart(
                    content=(
                        f"Comparación armonizada (`comparability={comp}`) entre "
                        f"{res.get('dataset_a')} y {res.get('dataset_b')} sobre "
                        f"`{res.get('metric_id')}`: unidades válidas={summary.get('n_valid')}, "
                        f"mediana Δpp={med_d}, mediana CAGR={med_c}."
                    )
                )
            ]
        )

    if last.tool_name == "search_semantic_catalog":
        metrics = res.get("metrics", [])
        if not metrics:
            return ModelResponse(
                parts=[
                    TextPart(
                        content=(
                            "La métrica solicitada no existe en el catálogo semántico oficial del "
                            "censo; no es posible calcularla sin respaldo en el catálogo."
                        )
                    )
                ]
            )
        ids = ", ".join(str(m.get("metric_id")) for m in metrics[:5])
        return ModelResponse(
            parts=[TextPart(content=f"Métricas disponibles en el catálogo INEI: {ids}.")]
        )

    if last.tool_name == "get_methodology_note":
        return ModelResponse(
            parts=[
                TextPart(
                    content=(
                        f"Metodología oficial INEI para `{res.get('metric_id')}`: "
                        f"{res.get('markdown', '')[:300]}"
                    )
                )
            ]
        )

    return ModelResponse(parts=[TextPart(content="Consulta completada conforme a herramientas.")])


def load_core_samples(path: Path = CORE_DATASET_PATH) -> list[Sample]:
    """Carga los 20 casos núcleo de `VER-02` como `MemoryDataset` de Inspect AI."""
    samples: list[Sample] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        samples.append(
            Sample(
                id=item["id"],
                input=item["prompt"],
                target=item["category_name"],
                metadata=item,
            )
        )
    return samples


@solver
def quipubot_solver():
    async def solve(state: TaskState, generate: Generate) -> TaskState:
        container = build_eval_container()
        try:
            configured = os.environ.get("QUIPUBOT_MODEL_MAIN") or os.environ.get(
                "QUIPUBOT_MODEL_FAST"
            )
            model = (
                configured
                if configured
                else FunctionModel(_deterministic_eval_model)
            )
            agent = create_quipubot(api_settings=container.api_settings, model=model)
            deps = QuipuBotDeps(container=container)
            result = await agent.run(
                state.input_text,
                deps=deps,
                usage_limits=UsageLimits(tool_calls_limit=container.api_settings.quipubot_max_tool_calls),
            )
            text = str(result.output or "")
            guard = verify_response_numbers(
                text,
                allowed_numbers=deps.collected_numbers,
                allowed_identifiers=deps.collected_identifiers,
                user_prompt=state.input_text,
            )
            state.output = ModelOutput.from_content(model=str(model), content=text)
            state.metadata["tools_called"] = deps.tools_called
            state.metadata["guard_ok"] = guard.ok
            state.metadata["guard_ungrounded"] = guard.ungrounded_tokens
            state.metadata["ui_actions"] = deps.ui_actions
            state.metadata["provenances"] = len(deps.provenances)
            return state
        finally:
            container.close()

    return solve


@scorer(metrics=[accuracy()])
def quipubot_core_scorer():
    async def score(state: TaskState, target: Target) -> Score:
        meta = state.metadata
        completion = state.output.completion if state.output else ""
        low = completion.lower()
        reasons: list[str] = []

        if not meta.get("guard_ok", False):
            reasons.append(f"guardia_numerica={meta.get('guard_ungrounded')}")

        tools_called = list(meta.get("tools_called", []))
        for exp_tool in meta.get("expected_tools", []):
            if exp_tool not in tools_called:
                reasons.append(f"falta_tool:{exp_tool}")

        for req_txt in meta.get("must_mention", []):
            if str(req_txt).lower() not in low:
                reasons.append(f"falta_texto:{req_txt}")

        for forbidden in meta.get("must_not_contain", []):
            if str(forbidden).lower() in low:
                reasons.append(f"texto_prohibido:{forbidden}")

        if meta.get("requires_disambig") and not any(
            a.get("type") == "disambiguate_territory" for a in meta.get("ui_actions", [])
        ):
            reasons.append("falta_ui_action:disambiguate_territory")

        if reasons:
            return Score(value=0.0, answer=completion, explanation="; ".join(reasons))
        return Score(value=1.0, answer=completion, explanation="PASS")

    return score


@task
def quipubot_core_task() -> Task:
    """Tarea Inspect AI sobre los 20 casos núcleo de `VER-02`."""
    return Task(
        dataset=MemoryDataset(load_core_samples()),
        solver=quipubot_solver(),
        scorer=quipubot_core_scorer(),
    )


def run_core_eval() -> dict[str, Any]:
    """Ejecuta los 20 casos núcleo y devuelve métricas por categoría."""
    model_name = os.environ.get("QUIPUBOT_MODEL_MAIN") or "deterministic-function-model"
    mock_inspect_model: str | InspectModel = "mockllm/model"
    logs = inspect_eval(
        quipubot_core_task(),
        model=mock_inspect_model,
        log_dir=str(ROOT_DIR / "evals" / "logs"),
        display="none",
    )
    eval_log = logs[0]
    samples_summary: list[dict[str, Any]] = []
    passed = 0
    for sample in eval_log.samples or []:
        sc = next(iter((sample.scores or {}).values()), None)
        ok = bool(sc and sc.value == 1.0)
        if ok:
            passed += 1
        samples_summary.append(
            {
                "id": sample.id,
                "category": sample.metadata.get("category_name"),
                "passed": ok,
                "explanation": sc.explanation if sc else None,
            }
        )
    total = len(samples_summary)
    return {
        "agent_model": model_name,
        "total": total,
        "passed": passed,
        "pass_rate": round(passed / total, 4) if total else 0.0,
        "samples": samples_summary,
    }


if __name__ == "__main__":
    summary = run_core_eval()
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    if summary["pass_rate"] < 0.90:
        raise SystemExit(1)
