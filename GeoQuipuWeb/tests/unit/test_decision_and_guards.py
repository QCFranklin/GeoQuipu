"""Pruebas unitarias de Fase 3: servicios de decisión, traductor ciudadano y guardas."""

from __future__ import annotations

import asyncio
import json
import shutil
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic_ai import RunContext, RunUsage
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, DeltaToolCalls, FunctionModel
from pydantic_ai.models.test import TestModel

from geoquipu_api.agent import (
    QuipuBotDeps,
    audit_quipubot_response,
    resolve_template_slots,
    verify_entity_number_binding,
    verify_epistemic_safety,
)
from geoquipu_api.agent.tools import (
    tool_benchmark_territory,
    tool_build_decision_brief,
    tool_rank_territories,
)
from geoquipu_api.deps import AppContainer, InMemoryStateBackend, create_app_container
from geoquipu_api.main import create_app
from geoquipu_api.services import benchmark_territory, build_decision_brief, rank_territories
from geoquipu_api.services.contracts import (
    DecisionBriefRequest,
    TerritoryBenchmarkRequest,
    TerritoryRankRequest,
)
from geoquipu_api.services.plain_caveats import (
    format_plain_metric_value,
    translate_quality_flags,
)
from geoquipu_api.settings import ApiSettings
from geoquipu_core import ComparabilityLevel, GeoLevel, QualityFlag, Settings

ROOT_DIR = Path(__file__).resolve().parents[2]


class _DecisionFakeResult:
    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self.result_rows = rows
        self.column_names = ["geo_id", "parent_geo_id", "num", "den", "n_excluded"]


class _DecisionClickHouse:
    def query(self, sql: str, parameters: dict[str, Any] | None = None) -> _DecisionFakeResult:
        sql_low = sql.lower()
        if "pob_analfabetismo_15mas" in sql_low or "viv_agua_red_publica" in sql_low:
            is_water = "viv_agua_red_publica" in sql_low
            if "'pais'" in sql_low:
                return _DecisionFakeResult(
                    [("pais:PER", None, 28500.0, 38000.0, 30)]
                    if is_water
                    else [("pais:PER", None, 2408.0, 48020.0, 15)]
                )
            if "'departamento'" in sql_low:
                return _DecisionFakeResult(
                    [
                        ("dpto:27", "pais:PER", 23510.0, 30020.0, 45),
                        ("dpto:08", "pais:PER", 7000.0, 10000.0, 12),
                    ]
                    if is_water
                    else [
                        ("dpto:27", "pais:PER", 2008.0, 40020.0, 11),
                        ("dpto:08", "pais:PER", 400.0, 8000.0, 2),
                    ]
                )
            if "'provincia'" in sql_low:
                return _DecisionFakeResult(
                    [
                        ("prov:2701", "dpto:27", 23510.0, 30020.0, 45),
                        ("prov:0801", "dpto:08", 7000.0, 10000.0, 12),
                    ]
                    if is_water
                    else [
                        ("prov:2701", "dpto:27", 2008.0, 40020.0, 11),
                        ("prov:0801", "dpto:08", 400.0, 8000.0, 2),
                    ]
                )
            if is_water:
                return _DecisionFakeResult(
                    [
                        ("dist:270101", "prov:2701", 8200.0, 10000.0, 20),
                        ("dist:270122", "prov:2701", 6200.0, 10000.0, 15),
                        ("dist:270132", "prov:2701", 9100.0, 10000.0, 10),
                        # Distrito con n < 30 para probar exclusión por baja confiabilidad
                        ("dist:270102", "prov:2701", 10.0, 20.0, 0),
                        ("dist:080101", "prov:0801", 7000.0, 10000.0, 12),
                    ]
                )
            return _DecisionFakeResult(
                [
                    ("dist:270101", "prov:2701", 500.0, 20000.0, 5),
                    ("dist:270122", "prov:2701", 1200.0, 10000.0, 4),
                    ("dist:270132", "prov:2701", 300.0, 10000.0, 2),
                    ("dist:270102", "prov:2701", 8.0, 20.0, 0),
                    ("dist:080101", "prov:0801", 400.0, 8000.0, 2),
                ]
            )
        return _DecisionFakeResult([])

    def close(self) -> None:
        return None


def _build_decision_container(tmp_path: Path) -> AppContainer:
    rel_copy = tmp_path / "release" / "dr-dev-r0"
    shutil.copytree(ROOT_DIR / "data" / "release" / "dr-dev-r0", rel_copy)

    settings = Settings(
        geoquipu_data_dir=tmp_path,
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
        clickhouse_client=_DecisionClickHouse(),
        state_backend=InMemoryStateBackend(),
    )


def _parse_sse_events(body_text: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for block in body_text.strip().split("\n\n"):
        lines = [line for line in block.splitlines() if line.strip()]
        ev_name = ""
        ev_data: dict[str, Any] = {}
        for line in lines:
            if line.startswith("event: "):
                ev_name = line.removeprefix("event: ").strip()
            elif line.startswith("data: "):
                ev_data = json.loads(line.removeprefix("data: ").strip())
        if ev_name:
            events.append({"event": ev_name, "data": ev_data})
    return events


def test_plain_caveats_translations_and_formatting() -> None:
    """Verifica traducción ciudadana de banderas de calidad y unidades."""
    assert format_plain_metric_value(23.24, "percent") == "23.2%"
    assert format_plain_metric_value(2.5, "pp") == "+2.5 p.p."
    assert format_plain_metric_value(1850.5, "monetary_pen") == "S/ 1,850.50"
    assert format_plain_metric_value(15432.0, "count") == "15,432"

    low_rel = translate_quality_flags([QualityFlag.LOW_RELIABILITY])
    assert low_rel.trust_level == "media"
    assert "pocos casos" in low_rel.plain_warnings[0].lower()

    unreliable = translate_quality_flags([QualityFlag.CV_NO_CONFIABLE], dataset_kind="encuesta")
    assert unreliable.trust_level == "precaucion"
    assert "margen de error muy alto" in unreliable.plain_warnings[0].lower()

    cv_ref = translate_quality_flags(
        [QualityFlag.CV_REFERENCIAL],
        dataset_kind="encuesta",
        level_adjusted=True,
    )
    assert cv_ref.trust_level == "media"
    assert len(cv_ref.plain_warnings) == 2

    no_comp = translate_quality_flags(
        [],
        comparability=ComparabilityLevel.NO_COMPARABLE,
    )
    assert no_comp.trust_level == "precaucion"
    assert "no se puede comparar" in no_comp.plain_warnings[0].lower()


def test_decision_services_and_endpoints(tmp_path: Path) -> None:
    """Prueba ranking (excluyendo n<30), benchmark jerárquico, ficha combinada y REST."""
    container = _build_decision_container(tmp_path)
    try:
        # 1. Ranking por mayor necesidad en agua (polarity: higher_is_better -> ascendente)
        ranked = rank_territories(
            container,
            TerritoryRankRequest(
                dataset_id="censo_2025",
                metric_id="viv_agua_red_publica",
                geo_level=GeoLevel.DISTRITO,
                parent_geo_id="prov:2701",
                goal="highest_need",
                limit=5,
                exclude_unreliable=True,
            ),
        )
        assert ranked.sort_direction == "asc"
        assert ranked.excluded_unreliable_count == 1
        assert ranked.items[0].geo_id == "dist:270122"
        assert ranked.items[0].display_value == pytest.approx(62.0)

        # 2. Benchmark de Miraflores (dist:270122) contra provincia/departamento/país
        bench = benchmark_territory(
            container,
            TerritoryBenchmarkRequest(
                dataset_id="censo_2025",
                metric_id="viv_agua_red_publica",
                focus_geo_id="dist:270122",
            ),
        )
        assert bench.focus_value == pytest.approx(62.0)
        assert [ref.geo_level for ref in bench.references] == [
            "provincia",
            "departamento",
            "pais",
        ]
        assert bench.references[0].comparison_status == "below_reference"

        # 3. Ficha multidimensional Censo 2025 + comparación 2017↔2025
        brief = build_decision_brief(
            container,
            DecisionBriefRequest(
                focus_geo_id="dist:270132",
                dataset_id="censo_2025",
                compare_dataset_id="censo_2017",
                metric_ids=["viv_agua_red_publica"],
            ),
        )
        assert len(brief.census_indicators) == 1
        assert brief.census_indicators[0].geo_id == "dist:270132"
        assert brief.census_indicators[0].dataset_id == "censo_2025"

        # 4. Endpoints REST /api/v1/decision/{rank,benchmark,brief}
        app = create_app(container=container)
        with TestClient(app) as client:
            r_rank = client.post(
                "/api/v1/decision/rank",
                json={
                    "dataset_id": "censo_2025",
                    "metric_id": "viv_agua_red_publica",
                    "geo_level": "distrito",
                    "parent_geo_id": "prov:2701",
                    "goal": "highest_need",
                    "limit": 5,
                },
            )
            assert r_rank.status_code == 200
            assert r_rank.json()["items"][0]["geo_id"] == "dist:270122"

            r_bench = client.post(
                "/api/v1/decision/benchmark",
                json={
                    "dataset_id": "censo_2025",
                    "metric_id": "viv_agua_red_publica",
                    "focus_geo_id": "dist:270122",
                },
            )
            assert r_bench.status_code == 200
            assert r_bench.json()["references"][0]["geo_id"] == "prov:2701"

            r_brief = client.post(
                "/api/v1/decision/brief",
                json={"focus_geo_id": "dist:270101"},
            )
            assert r_brief.status_code == 200
            assert r_brief.json()["focus_geo_id"] == "dist:270101"

            # Ficha con degradación limpia cuando no hay ClickHouse disponible
            no_ch_container = create_app_container(
                settings=container.settings,
                api_settings=container.api_settings,
                clickhouse_client=None,
                state_backend=InMemoryStateBackend(),
            )
            try:
                partial_brief = build_decision_brief(
                    no_ch_container,
                    DecisionBriefRequest(focus_geo_id="dpto:08"),
                )
                assert partial_brief.census_indicators == []
                assert partial_brief.plain_caveats
            finally:
                no_ch_container.close()
    finally:
        container.close()


def test_guards_year_entity_binding_and_epistemic_safety() -> None:
    """Verifica guardas anti-año incorrecto, cruce de entidades y afirmaciones causales."""
    # 1. Año consultado (2025) vs año inventado (2017)
    year_res = audit_quipubot_response(
        "Según el censo 2017, Lima registró 82.0% de acceso a agua.",
        allowed_numbers={82.0},
        allowed_years={2025.0},
        entity_values={"Lima": {82.0}},
    )
    assert year_res.ok is False
    assert "2017" in year_res.ungrounded_tokens

    # 2. Cruce de entidades: Cusco tiene 24.1 y Lima tiene 23.2; respuesta las intercambia
    swapped = verify_entity_number_binding(
        "Cusco tuvo 23.2% de pobreza monetaria, mientras Lima tuvo 24.1%.",
        entity_values={"Cusco": {24.1}, "Lima": {23.2}},
        allowed_years={2024.0},
    )
    assert len(swapped) == 2

    # 3. Afirmación causal sin negar vs negación permitida + prescripción categórica
    assert verify_epistemic_safety("La falta de agua causa pobreza en este distrito.")
    assert not verify_epistemic_safety(
        "Estas cifras muestran una brecha asociada y no implican causalidad directa."
    )
    assert verify_epistemic_safety("Debes invertir todo el presupuesto en este distrito.")

    # 4. Slots deterministas de plantilla
    rendered = resolve_template_slots(
        "En {{territorio}} el indicador fue {{valor}}.",
        {"territorio": "Lima", "valor": "82.0%"},
    )
    assert rendered == "En Lima el indicador fue 82.0%."
    with pytest.raises(ValueError):
        resolve_template_slots(
            "En {{territorio}} el valor fue {{faltante}}.",
            {"territorio": "Lima"},
        )


def test_decision_tools_and_sse_decision_card_stream(tmp_path: Path) -> None:
    """Verifica herramientas 10-12 en QuipuBot y evento SSE `decision_card` con reintento."""
    container = _build_decision_container(tmp_path)
    try:
        async def _check_tools() -> None:
            deps = QuipuBotDeps(container=container)
            ctx = RunContext(deps=deps, model=TestModel(), usage=RunUsage())
            r_out = await tool_rank_territories(
                ctx,
                metric_id="viv_agua_red_publica",
                dataset_id="censo_2025",
                parent_geo_id="prov:2701",
            )
            assert r_out["items"][0]["geo_id"] == "dist:270122"

            b_out = await tool_benchmark_territory(
                ctx,
                metric_id="viv_agua_red_publica",
                focus_geo_id="dist:270122",
                dataset_id="censo_2025",
            )
            assert b_out["focus_value"] == pytest.approx(62.0)

            brief_out = await tool_build_decision_brief(
                ctx,
                focus_geo_id="dist:270132",
                metric_ids=["viv_agua_red_publica"],
            )
            assert brief_out["focus_geo_id"] == "dist:270132"
            assert len(deps.decision_cards) == 3
            assert 2025.0 in deps.collected_years

        asyncio.run(_check_tools())

        def _fake_model_epistemic(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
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
                            tool_name="benchmark_territory",
                            args={
                                "metric_id": "viv_agua_red_publica",
                                "focus_geo_id": "dist:270122",
                                "dataset_id": "censo_2025",
                            },
                        )
                    ]
                )
            if not has_correction:
                # Respuesta con año incorrecto (2017) y afirmación causal para disparar guardia
                return ModelResponse(
                    parts=[
                        TextPart(
                            content="En 2017 la cobertura de 62.0% causa menos empleo."
                        )
                    ]
                )
            return ModelResponse(
                parts=[
                    TextPart(
                        content=(
                            "En el censo 2025, Miraflores registra 62.0% en este indicador."
                        )
                    )
                ]
            )

        async def _fake_stream(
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
                        name="benchmark_territory",
                        json_args=json.dumps(
                            {
                                "metric_id": "viv_agua_red_publica",
                                "focus_geo_id": "dist:270122",
                                "dataset_id": "censo_2025",
                            }
                        ),
                        tool_call_id="call_bench_1",
                    )
                }
                return
            yield "En 2017 la cobertura de 62.0% causa menos empleo."

        app = create_app(
            container=container,
            quipubot_model=FunctionModel(
                _fake_model_epistemic,
                stream_function=_fake_stream,
            ),
        )
        with TestClient(app) as client:
            resp = client.post(
                "/api/v1/chat/stream",
                json={
                    "message": "¿Cómo está Miraflores en acceso a agua?",
                    "dataset_id": "censo_2025",
                    "audience_mode": "simple",
                    "user_profile": "emprendedor",
                },
            )
            assert resp.status_code == 200
            events = _parse_sse_events(resp.text)
            event_names = [e["event"] for e in events]
            assert "decision_card" in event_names
            assert "provenance" in event_names
            text = "".join(e["data"]["delta"] for e in events if e["event"] == "text_delta")
            assert "62.0%" in text
            assert "2017" not in text
    finally:
        container.close()
