"""Pruebas unitarias de QuipuBot (8 tools, guardias, SSE) y servidor MCP [SPEC-03, VER-02]."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from fastapi.testclient import TestClient
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from pydantic_ai import RunContext, RunUsage
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.fallback import FallbackModel
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, DeltaToolCalls, FunctionModel
from pydantic_ai.models.test import TestModel

from geoquipu_api.agent import (
    QuipuBotDeps,
    build_message_history,
    build_quipubot_system_prompt,
    resolve_quipubot_model,
    verify_response_numbers,
)
from geoquipu_api.agent.tools import (
    tool_compare_intercensal,
    tool_emit_ui_action,
    tool_execute_safe_sql,
    tool_get_methodology_note,
    tool_query_certified_metric,
    tool_resolve_territory,
    tool_run_classic_analysis,
    tool_run_spatial_analysis,
    tool_search_semantic_catalog,
)
from geoquipu_api.deps import AppContainer, InMemoryStateBackend, create_app_container
from geoquipu_api.main import create_app
from geoquipu_api.settings import ApiSettings
from geoquipu_core import Settings, get_settings

ROOT_DIR = Path(__file__).resolve().parents[2]


class _FakeClickHouseResult:
    def __init__(self, rows: list[tuple[Any, ...]], cols: list[str] | None = None) -> None:
        self.result_rows = rows
        self.column_names = cols or ["geo_id", "parent_geo_id", "num", "den", "n_excluded"]


class _AgentFixtureClickHouse:
    def query(self, sql: str, parameters: dict[str, Any] | None = None) -> _FakeClickHouseResult:
        sql_low = sql.lower()
        if "from ubigeo_crosswalk" in sql_low:
            return _FakeClickHouseResult([], ["crosswalk_id"])
        if "from agregados_territoriales" in sql_low and "order by geo_id" in sql_low:
            rows = [
                (f"dist:1501{idx:02d}", "prov:1501", float(5000 + idx * 10), float(15000 + idx))
                for idx in range(1, 36)
            ]
            return _FakeClickHouseResult(rows, ["geo_id", "parent_geo_id", "num_val", "den_val"])
        if "pob_analfabetismo_15mas" in sql_low:
            if "'censo_2017'" in sql_low:
                return _FakeClickHouseResult(
                    [
                        ("dist:150101", "prov:1501", 6500.0, 210000.0, 120),
                        ("dist:150122", "prov:1501", 820.0, 82000.0, 45),
                        ("dist:080101", "prov:0801", 1900.0, 48000.0, 20),
                    ]
                )
            return _FakeClickHouseResult(
                [
                    ("dist:150101", "prov:1501", 5100.0, 225000.0, 90),
                    ("dist:150122", "prov:1501", 700.0, 86000.0, 35),
                    ("dist:080101", "prov:0801", 1500.0, 51000.0, 15),
                ]
            )
        return _FakeClickHouseResult([])

    def close(self) -> None:
        return None


def _build_test_container() -> AppContainer:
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
        clickhouse_client=_AgentFixtureClickHouse(),
        state_backend=InMemoryStateBackend(),
    )


def _make_run_ctx(deps: QuipuBotDeps) -> RunContext[QuipuBotDeps]:
    return RunContext(deps=deps, model=TestModel(), usage=RunUsage())


def _parse_sse_events(body_text: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for block in body_text.strip().split("\n\n"):
        if not block.strip():
            continue
        item: dict[str, Any] = {}
        for line in block.splitlines():
            if line.startswith("id: "):
                item["id"] = int(line[4:])
            elif line.startswith("event: "):
                item["event"] = line[7:]
            elif line.startswith("data: "):
                item["data"] = json.loads(line[6:])
        if item:
            events.append(item)
    return events


async def _run_all_eight_quipubot_tools_and_guards() -> None:
    container = _build_test_container()
    try:
        deps = QuipuBotDeps(container=container)
        ctx = _make_run_ctx(deps)

        # 1. resolve_territory (ambiguo y exacto)
        amb = await tool_resolve_territory(ctx, "Miraflores")
        assert amb["ambiguous"] is True
        assert any(a["type"] == "disambiguate_territory" for a in deps.ui_actions)

        exact = await tool_resolve_territory(ctx, "150101")
        assert exact["selected_geo_id"] == "dist:150101"

        # 2. search_semantic_catalog
        cat = await tool_search_semantic_catalog(ctx, "agua red pública")
        assert cat["count"] >= 1

        # 3. query_certified_metric (válida y no encontrada)
        q_ok = await tool_query_certified_metric(ctx, "censo_2017", "pob_analfabetismo_15mas")
        assert q_ok["summary"]["n_valid"] == 3
        q_err = await tool_query_certified_metric(ctx, "censo_2017", "metrica_inventada")
        assert q_err["blocked"] is True
        assert q_err["code"] == "METRIC_NOT_FOUND"

        # 4. compare_intercensal (válida y bloqueada `no_comparable`)
        cmp_ok = await tool_compare_intercensal(ctx, "pob_analfabetismo_15mas")
        assert cmp_ok["comparability"] == "exacta"
        cmp_blocked = await tool_compare_intercensal(ctx, "pob_con_discapacidad")
        assert cmp_blocked["blocked"] is True
        assert cmp_blocked["code"] == "METRIC_NOT_COMPARABLE"

        # 5. run_classic_analysis
        cl_res = await tool_run_classic_analysis(
            ctx,
            "wilson_ci",
            dataset_id="censo_2017",
            agg_ratio="hogares_sobre_pob",
            geo_level="distrito",
        )
        assert cl_res["summary"]["operation"] == "wilson_ci"

        # 6. run_spatial_analysis
        sp_res = await tool_run_spatial_analysis(
            ctx,
            "moran_global",
            dataset_id="censo_2017",
            agg_field="hogares_sobre_pob",
            geo_level="distrito",
            permutations=99,
        )
        assert sp_res["summary"]["operation"] == "moran_global"

        # 7. get_methodology_note
        note = await tool_get_methodology_note(ctx, metric_id="pob_con_discapacidad")
        assert "no_comparable" in note["comparability"]

        # 8. emit_ui_action
        ui = await tool_emit_ui_action(ctx, "open_table", {"metric_id": "pob_analfabetismo_15mas"})
        assert ui["accepted"] is True

        # Fallback SQL deshabilitado por defecto
        sql_res = await tool_execute_safe_sql(ctx, "SELECT 1")
        assert sql_res["blocked"] is True

        # Verificación numérica (guards.py)
        good_guard = verify_response_numbers(
            "Se analizaron 3 distritos válidos de 2017 en el distrito 150101.",
            allowed_numbers=deps.collected_numbers,
            allowed_identifiers=deps.collected_identifiers,
            user_prompt="Dame el distrito 150101 en 2017",
        )
        assert good_guard.ok is True

        bad_guard = verify_response_numbers(
            "El analfabetismo inventado fue 99.8% según estimación libre.",
            allowed_numbers=deps.collected_numbers,
            allowed_identifiers=deps.collected_identifiers,
            user_prompt="Analfabetismo 2017",
        )
        assert bad_guard.ok is False
        assert "99.8" in bad_guard.ungrounded_tokens

        # Ventana acotada de historial (<= 20 mensajes)
        hist = [{"role": "user", "content": f"Mensaje {i}"} for i in range(30)]
        trimmed = build_message_history(hist, max_messages=20, max_tokens=16_000)
        assert len(trimmed) == 20
    finally:
        container.close()


def test_all_eight_quipubot_tools_and_guards() -> None:
    asyncio.run(_run_all_eight_quipubot_tools_and_guards())


def test_sse_stream_and_numeric_guard_retry() -> None:
    container = _build_test_container()
    try:

        def _fake_model_with_retry(
            messages: list[ModelMessage],
            info: AgentInfo,
        ) -> ModelResponse:
            has_tool_return = any(
                isinstance(msg, ModelRequest)
                and any(isinstance(p, ToolReturnPart) for p in msg.parts)
                for msg in messages
            )
            has_correction = any(
                isinstance(msg, ModelRequest)
                and any(
                    "CORRECCIÓN OBLIGATORIA" in str(getattr(p, "content", "")) for p in msg.parts
                )
                for msg in messages
            )
            if not has_tool_return:
                return ModelResponse(
                    parts=[
                        ToolCallPart(
                            tool_name="query_certified_metric",
                            args={
                                "dataset_id": "censo_2017",
                                "metric_id": "pob_analfabetismo_15mas",
                                "geo_level": "distrito",
                            },
                        )
                    ]
                )
            if not has_correction:
                # 1er intento alucina 88.77; el guardia debe detectarlo y pedir corrección
                return ModelResponse(
                    parts=[TextPart(content="La tasa observada fue 88.77% en total.")]
                )
            return ModelResponse(
                parts=[TextPart(content="En 2017 se evaluaron 3 distritos válidos según el INEI.")]
            )

        async def _fake_stream_with_retry(
            messages: list[ModelMessage],
            info: AgentInfo,
        ) -> AsyncIterator[str | DeltaToolCalls]:
            has_tool_return = any(
                isinstance(msg, ModelRequest)
                and any(isinstance(p, ToolReturnPart) for p in msg.parts)
                for msg in messages
            )
            if not has_tool_return:
                yield {
                    0: DeltaToolCall(
                        name="query_certified_metric",
                        json_args=json.dumps(
                            {
                                "dataset_id": "censo_2017",
                                "metric_id": "pob_analfabetismo_15mas",
                                "geo_level": "distrito",
                            }
                        ),
                        tool_call_id="call_q1",
                    )
                }
                return
            yield "La tasa observada fue 88.77% en total."

        app = create_app(
            container=container,
            quipubot_model=FunctionModel(
                _fake_model_with_retry,
                stream_function=_fake_stream_with_retry,
            ),
        )
        with TestClient(app) as client:
            resp = client.post(
                "/api/v1/chat/stream",
                json={"message": "¿Cuál es el analfabetismo en 2017?", "dataset_id": "censo_2017"},
            )
            assert resp.status_code == 200
            events = _parse_sse_events(resp.text)
            names = [e["event"] for e in events]
            assert "tool_start" in names
            assert "tool_end" in names
            assert "ui_action" in names
            assert "text_delta" in names
            assert "provenance" in names
            assert names[-1] == "done"
            ids = [e["id"] for e in events]
            assert ids == list(range(1, len(events) + 1))

            full_text = "".join(e["data"]["delta"] for e in events if e["event"] == "text_delta")
            assert "88.77" not in full_text
            assert "3 distritos válidos" in full_text
    finally:
        container.close()


async def _run_mcp_streamable_http_tools_1_to_7() -> None:
    container = _build_test_container()
    app = create_app(container=container)
    try:
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with (
                httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8000") as client,
                streamable_http_client(
                    "http://127.0.0.1:8000/mcp",
                    http_client=cast(Any, client),
                ) as (
                    read_stream,
                    write_stream,
                ),
                ClientSession(read_stream, write_stream) as session,
            ):
                await session.initialize()
                tools_resp = await session.list_tools()
                tool_names = {t.name for t in tools_resp.tools}
                assert tool_names == {
                    "resolve_territory",
                    "search_semantic_catalog",
                    "query_certified_metric",
                    "compare_intercensal",
                    "run_classic_analysis",
                    "run_spatial_analysis",
                    "get_methodology_note",
                    "rank_territories",
                    "benchmark_territory",
                    "build_decision_brief",
                }
                assert "emit_ui_action" not in tool_names
                assert "execute_safe_sql" not in tool_names

                bench = await session.call_tool(
                    "benchmark_territory",
                    {
                        "dataset_id": "censo_2017",
                        "metric_id": "pob_analfabetismo_15mas",
                        "focus_geo_id": "dist:150101",
                    },
                )
                assert bench.is_error is False
                bench_data = json.loads(getattr(bench.content[0], "text", ""))
                assert bench_data["focus_geo_id"] == "dist:150101"
                assert len(bench_data["references"]) == 3

                ind = await session.call_tool(
                    "query_certified_metric",
                    {
                        "dataset_id": "censo_2017",
                        "metric_id": "pob_analfabetismo_15mas",
                        "geo_level": "distrito",
                    },
                )
                assert ind.is_error is False
                first_content = ind.content[0]
                text_payload = getattr(first_content, "text", "")
                payload = json.loads(text_payload)
                assert payload["provenance"]["metric_id"] == "pob_analfabetismo_15mas"

                blocked = await session.call_tool(
                    "compare_intercensal",
                    {"metric_canonical_id": "pob_con_discapacidad"},
                )
                blocked_content = blocked.content[0]
                blocked_data = json.loads(getattr(blocked_content, "text", ""))
                assert blocked_data["blocked"] is True
                assert blocked_data["code"] == "METRIC_NOT_COMPARABLE"
    finally:
        container.close()


def test_mcp_streamable_http_tools_1_to_7() -> None:
    asyncio.run(_run_mcp_streamable_http_tools_1_to_7())


def test_resolve_quipubot_model_fallback_configurations(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verifica resolución de modelo único y respaldo con segunda API key o proveedor."""
    try:
        # 1. Sin respaldo: retorna el string primario tal cual
        monkeypatch.setenv("QUIPUBOT_MODEL_MAIN", "google:gemini-2.5-flash")
        monkeypatch.setenv("QUIPUBOT_MODEL_FALLBACK", "")
        monkeypatch.setenv("QUIPUBOT_FALLBACK_API_KEY", "")
        monkeypatch.setenv("GOOGLE_API_KEY", "primary-google-key")
        get_settings.cache_clear()

        api_cfg_single = ApiSettings(quipubot_fallback_api_key="")
        single = resolve_quipubot_model(api_cfg_single)
        assert single == "google:gemini-2.5-flash"

        # 2. Segunda API key para el mismo modelo/proveedor (sin definir QUIPUBOT_MODEL_FALLBACK)
        api_cfg_same_model = ApiSettings(quipubot_fallback_api_key="backup-google-key")
        fb_same = resolve_quipubot_model(api_cfg_same_model)
        assert isinstance(fb_same, FallbackModel)
        assert len(fb_same.models) == 2
        assert fb_same.models[0].model_name == "gemini-2.5-flash"
        assert fb_same.models[1].model_name == "gemini-2.5-flash"

        # 3. Otro modelo y clave dedicada (p. ej. OpenAI de respaldo)
        monkeypatch.setenv("QUIPUBOT_MODEL_FALLBACK", "openai:gpt-4o-mini")
        get_settings.cache_clear()
        api_cfg_other = ApiSettings(quipubot_fallback_api_key="backup-openai-key")
        fb_other = resolve_quipubot_model(api_cfg_other)
        assert isinstance(fb_other, FallbackModel)
        assert fb_other.models[0].model_name == "gemini-2.5-flash"
        assert fb_other.models[1].model_name == "gpt-4o-mini"

        # 4. Otro modelo leyendo la variable estándar del proveedor (OPENAI_API_KEY)
        monkeypatch.setenv("OPENAI_API_KEY", "std-openai-key")
        get_settings.cache_clear()
        api_cfg_env = ApiSettings(quipubot_fallback_api_key="")
        fb_env = resolve_quipubot_model(api_cfg_env)
        assert isinstance(fb_env, FallbackModel)
        assert fb_env.models[1].model_name == "gpt-4o-mini"
    finally:
        get_settings.cache_clear()


def test_quipubot_sse_fallback_on_quota_error() -> None:
    """Si la API primaria falla por cuota/límite (429), FallbackModel conmuta a la secundaria."""
    container = _build_test_container()
    try:

        async def _quota_exceeded_stream(
            _messages: list[ModelMessage], _info: AgentInfo
        ) -> AsyncIterator[str | DeltaToolCalls]:
            raise ModelHTTPError(status_code=429, model_name="primary-quota", body="quota exceeded")
            yield ""  # pragma: no cover

        def _quota_exceeded_sync(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
            raise ModelHTTPError(status_code=429, model_name="primary-quota", body="quota exceeded")

        def _backup_sync(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
            return ModelResponse(
                parts=[
                    TextPart(content="Respuesta generada con el respaldo por 3 distritos válidos.")
                ]
            )

        async def _backup_stream(
            messages: list[ModelMessage], _info: AgentInfo
        ) -> AsyncIterator[str | DeltaToolCalls]:
            has_tool_return = any(
                isinstance(msg, ModelRequest)
                and any(isinstance(part, ToolReturnPart) for part in msg.parts)
                for msg in messages
            )
            if not has_tool_return:
                yield {
                    0: DeltaToolCall(
                        name="query_certified_metric",
                        json_args=json.dumps(
                            {
                                "dataset_id": "censo_2017",
                                "metric_id": "pob_analfabetismo_15mas",
                                "geo_level": "distrito",
                            }
                        ),
                        tool_call_id="call_fb1",
                    )
                }
                return
            yield "Consulta atendida por el respaldo: 3 distritos válidos reportados."

        fb_model = FallbackModel(
            FunctionModel(_quota_exceeded_sync, stream_function=_quota_exceeded_stream),
            FunctionModel(_backup_sync, stream_function=_backup_stream),
        )
        app = create_app(container=container, quipubot_model=fb_model)
        with TestClient(app) as client:
            resp = client.post(
                "/api/v1/chat/stream",
                json={"message": "¿Analfabetismo en 2017?", "dataset_id": "censo_2017"},
            )
            assert resp.status_code == 200
            events = _parse_sse_events(resp.text)
            assert events[-1]["event"] == "done"
            assert events[-1]["data"]["status"] == "ok"
            full_text = "".join(e["data"]["delta"] for e in events if e["event"] == "text_delta")
            assert "3 distritos válidos" in full_text
    finally:
        container.close()


def test_quipubot_resolve_includes_official_counts_and_focus_ranking() -> None:
    """Verifica conteos oficiales en resolve_territory y focus_geo_id/top_5 en consulta."""

    async def _run() -> None:
        container = _build_test_container()
        try:
            deps = QuipuBotDeps(container=container)
            ctx = RunContext(deps=deps, model=TestModel(), usage=RunUsage())

            resolved = await tool_resolve_territory(
                ctx, query="150131", dataset_id="censo_2017", geo_level="distrito"
            )
            assert resolved["selected_geo_id"] == "dist:150131"
            assert resolved["official_counts"]["pob_censada"] > 50_000
            assert not any(a["type"] == "open_profile" for a in deps.ui_actions)
            update_actions = [a for a in deps.ui_actions if a["type"] == "update_map"]
            assert update_actions
            assert update_actions[0]["payload"]["isolated_geo_id"] == "dist:150131"
            assert len(update_actions[0]["payload"]["focus_bbox"]) == 4
            assert any(a["type"] == "render_chart" for a in deps.ui_actions)

            focused = await tool_query_certified_metric(
                ctx,
                dataset_id="censo_2017",
                metric_id="pob_analfabetismo_15mas",
                geo_level="distrito",
                focus_geo_id="dist:080101",
                sort_by="highest",
                top_n=2,
            )
            assert len(focused["focused_rows"]) == 1
            assert focused["focused_rows"][0]["geo_id"] == "dist:080101"
            assert len(focused["sample_rows"]) == 2
            assert len(focused["top_5"]) == 3
            assert len(focused["bottom_5"]) == 3
            assert focused["top_5"][0]["display_value"] >= focused["top_5"][1]["display_value"]

            # Verificar herencia automática de ámbito al cambiar a distritos del departamento
            deps.ui_actions.clear()
            dpto_res = await tool_resolve_territory(
                ctx, query="Cusco", dataset_id="censo_2017", geo_level="departamento"
            )
            assert dpto_res["selected_geo_id"] == "dpto:08"
            dist_metric = await tool_query_certified_metric(
                ctx,
                dataset_id="censo_2017",
                metric_id="pob_analfabetismo_15mas",
                geo_level="distrito",
            )
            assert dist_metric["focused_rows"] == []
            dist_updates = [a for a in deps.ui_actions if a["type"] == "update_map"]
            assert dist_updates[-1]["payload"]["parent_geo_id"] == "dpto:08"
            assert dist_updates[-1]["payload"]["filter_prefix"] == "dist:08"
            assert dist_updates[-1]["payload"]["isolated_geo_id"] is None
            assert len(dist_updates[-1]["payload"]["focus_bbox"]) == 4
        finally:
            container.close()

    asyncio.run(_run())


def test_dynamic_quipubot_prompt_and_colloquial_catalog_search() -> None:
    """Verifica generación dinámica de prompt desde catálogo y búsqueda con sinónimos."""
    container = _build_test_container()
    try:
        prompt = build_quipubot_system_prompt(container.catalog)
        for metric_id in container.catalog.metrics:
            assert metric_id in prompt
        assert "pob_seguro_salud" not in prompt
        assert "pob_con_discapacidad" in prompt
        assert "[no comparable 2017-2025]" in prompt

        async def _check_search() -> None:
            deps = QuipuBotDeps(container=container)
            ctx = _make_run_ctx(deps)

            luz = await tool_search_semantic_catalog(ctx, "luz eléctrica en casa")
            assert luz["metrics"][0]["metric_id"] == "viv_electricidad_red_publica"

            desague = await tool_search_semantic_catalog(ctx, "desagüe")
            assert desague["metrics"][0]["metric_id"] == "viv_saneamiento_red_publica"

            wifi = await tool_search_semantic_catalog(ctx, "wifi")
            assert wifi["metrics"][0]["metric_id"] == "hog_internet"

            alumbrado = await tool_search_semantic_catalog(ctx, "luz electrica")
            assert alumbrado["metrics"][0]["metric_id"] == "viv_electricidad_red_publica"

            pobreza = await tool_search_semantic_catalog(ctx, "pobreza monetaria")
            assert pobreza["metrics"] == []

        asyncio.run(_check_search())
    finally:
        container.close()


def test_census_only_api_drops_survey_endpoint_and_keeps_honest_guard() -> None:
    """Verifica que /api/v1/query/survey fue retirado y el guardia bloquea cifras fuera de turno."""
    container = create_app_container(
        settings=Settings(geoquipu_data_dir=ROOT_DIR / "data", geoquipu_data_release="dr-dev-r0"),
        api_settings=ApiSettings(api_enable_clickhouse=False, api_enable_valkey=False),
        clickhouse_client=_AgentFixtureClickHouse(),
        state_backend=InMemoryStateBackend(),
    )
    try:
        app = create_app(container=container)
        with TestClient(app) as client:
            removed = client.post(
                "/api/v1/query/survey",
                headers={"Accept": "application/json"},
                json={"dataset_id": "enaho_2024", "metric_id": "enaho_pobreza_monetaria"},
            )
            assert removed.status_code == 404

            guard_ok = verify_response_numbers(
                "Los Censos 2017 y 2025 no miden pobreza monetaria; usa cobertura de agua.",
                allowed_numbers={2017.0, 2025.0},
                allowed_identifiers=set(),
                user_prompt="Pobreza monetaria en San Juan de Lurigancho",
            )
            assert guard_ok.ok is True
    finally:
        container.close()
