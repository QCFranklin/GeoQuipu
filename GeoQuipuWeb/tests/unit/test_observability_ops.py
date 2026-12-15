"""Pruebas de observabilidad, límites de tasa, cabeceras y hardening [OPS-01, OPS-02]."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from pydantic_ai.models.test import TestModel

from geoquipu_api.deps import (
    InMemoryStateBackend,
    create_app_container,
    verify_release_manifest_compatibility,
)
from geoquipu_api.main import create_app
from geoquipu_api.settings import ApiSettings
from geoquipu_api.telemetry import get_metrics_registry, record_agent_turn
from geoquipu_core import AnalysisPreconditionFailedError, Settings

ROOT_DIR = Path(__file__).resolve().parents[2]


class _FakeClickHouseResult:
    def __init__(self, rows: list[tuple[Any, ...]], cols: list[str] | None = None) -> None:
        self.result_rows = rows
        self.column_names = cols or ["geo_id", "parent_geo_id", "num", "den", "n_excluded"]


class _UnitClickHouseClient:
    def query(self, sql: str, parameters: dict[str, Any] | None = None) -> _FakeClickHouseResult:
        sql_low = sql.lower()
        if sql.strip().upper() == "SELECT 1":
            return _FakeClickHouseResult([(1,)], ["1"])
        if "from agregados_territoriales" in sql_low:
            return _FakeClickHouseResult([(1205527, 320100, 390400, "oficial")])
        if "pob_analfabetismo_15mas" in sql_low:
            return _FakeClickHouseResult(
                [
                    ("dist:150101", "prov:1501", 6500.0, 210000.0, 120),
                    ("dist:150122", "prov:1501", 820.0, 82000.0, 45),
                ]
            )
        return _FakeClickHouseResult([])


def _build_test_app(
    *,
    api_settings: ApiSettings | None = None,
    quipubot_model: object | None = None,
) -> TestClient:
    core_cfg = Settings(
        geoquipu_data_dir=ROOT_DIR / "data",
        geoquipu_data_release="dr-dev-r0",
        clickhouse_host="127.0.0.1",
        valkey_url="redis://127.0.0.1:6379/0",
    )
    api_cfg = api_settings or ApiSettings(
        api_enable_valkey=False,
        api_enable_clickhouse=False,
        api_rate_limit_enabled=True,
    )
    container = create_app_container(
        settings=core_cfg,
        api_settings=api_cfg,
        state_backend=InMemoryStateBackend(),
        clickhouse_client=_UnitClickHouseClient(),
    )
    app = create_app(container=container, api_settings=api_cfg, quipubot_model=quipubot_model)
    return TestClient(app)


def test_prometheus_metrics_exposes_http_and_cache_counters() -> None:
    get_metrics_registry().reset()
    with _build_test_app() as client:
        payload = {
            "dataset_id": "censo_2017",
            "metric_id": "pob_analfabetismo_15mas",
            "geo_level": "distrito",
            "mode": "aggregated",
        }
        first = client.post("/api/v1/query/indicator", json=payload)
        assert first.status_code == 200
        second = client.post("/api/v1/query/indicator", json=payload)
        assert second.status_code == 200

        # Ruta parametrizada no debe explotar cardinalidad por geo_id en Prometheus
        terr = client.get("/api/v1/territory/dpto:08", params={"dataset_id": "censo_2017"})
        assert terr.status_code == 200

        metrics_root = client.get("/metrics")
        metrics_v1 = client.get("/api/v1/metrics")
        assert metrics_root.status_code == 200
        assert metrics_v1.status_code == 200
        body = metrics_root.text
        assert 'geoquipu_cache_events_total{result="miss"} 1' in body
        assert 'geoquipu_cache_events_total{result="hit"} 1' in body
        expected_http = (
            'geoquipu_http_requests_total{method="POST",'
            'route="/api/v1/query/indicator",status="200"} 2'
        )
        assert expected_http in body
        assert 'route="/api/v1/territory/{geo_id:path}"' in body
        assert "dpto:08" not in body
        assert "geoquipu_http_request_duration_ms_bucket" in body


def test_security_headers_on_responses_and_errors() -> None:
    with _build_test_app() as client:
        ok_res = client.get("/api/v1/health")
        assert ok_res.status_code == 200
        assert ok_res.headers.get("x-content-type-options") == "nosniff"
        assert ok_res.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
        assert ok_res.headers.get("x-frame-options") == "DENY"
        assert (
            ok_res.headers.get("permissions-policy")
            == "geolocation=(), microphone=(), camera=()"
        )

        domain_err = client.get("/api/v1/territory/dist:999999")
        assert domain_err.status_code == 422
        assert domain_err.headers.get("x-content-type-options") == "nosniff"
        assert domain_err.headers.get("x-frame-options") == "DENY"

        not_found = client.get("/api/v1/ruta-inexistente")
        assert not_found.status_code == 404
        assert not_found.headers.get("x-content-type-options") == "nosniff"
        assert not_found.headers.get("x-frame-options") == "DENY"


def test_chat_rate_limit_minute_and_daily_quotas() -> None:
    per_min_cfg = ApiSettings(
        api_enable_valkey=False,
        api_enable_clickhouse=False,
        api_rate_limit_enabled=True,
        api_rate_limit_requests=60,
        api_chat_rate_limit_requests=2,
        api_chat_daily_limit_requests=10,
    )
    chat_body = {"message": "Consulta el indicador de analfabetismo", "dataset_id": "censo_2017"}
    with _build_test_app(api_settings=per_min_cfg, quipubot_model=TestModel()) as client:
        assert client.post("/api/v1/chat/stream", json=chat_body).status_code == 200
        assert client.post("/api/v1/chat/stream", json=chat_body).status_code == 200
        blocked = client.post("/api/v1/chat/stream", json=chat_body)
        assert blocked.status_code == 429
        assert "Retry-After" in blocked.headers
        assert client.get("/metrics").status_code == 200

    daily_cfg = ApiSettings(
        api_enable_valkey=False,
        api_enable_clickhouse=False,
        api_rate_limit_enabled=True,
        api_rate_limit_requests=60,
        api_chat_rate_limit_requests=10,
        api_chat_daily_limit_requests=2,
    )
    with _build_test_app(api_settings=daily_cfg, quipubot_model=TestModel()) as client:
        assert client.post("/api/v1/chat/stream", json=chat_body).status_code == 200
        assert client.post("/api/v1/chat/stream", json=chat_body).status_code == 200
        daily_blocked = client.post("/api/v1/chat/stream", json=chat_body)
        assert daily_blocked.status_code == 429
        assert daily_blocked.headers.get("retry-after") == "86400"


def test_release_manifest_compatibility_check(tmp_path: Path) -> None:
    manifest_file = tmp_path / "manifest.json"
    manifest_file.write_text(
        json.dumps({"release_id": "dr-test-r1", "min_api_version": "0.1.0"}),
        encoding="utf-8",
    )
    loaded = verify_release_manifest_compatibility(tmp_path, api_version="0.1.0")
    assert loaded is not None
    assert loaded["release_id"] == "dr-test-r1"

    manifest_file.write_text(
        json.dumps({"release_id": "dr-future-r1", "min_api_version": "99.0.0"}),
        encoding="utf-8",
    )
    try:
        verify_release_manifest_compatibility(tmp_path, api_version="0.1.0")
    except AnalysisPreconditionFailedError as exc:
        assert "99.0.0" in str(exc)
    else:
        raise AssertionError("Debió rechazar un release que exige versión futura de API.")


def test_agent_telemetry_and_optional_langfuse_without_pii(monkeypatch: Any) -> None:
    get_metrics_registry().reset()
    posted: list[dict[str, Any]] = []

    def _fake_post(url: str, **kwargs: Any) -> Any:
        posted.append({"url": url, "json": kwargs.get("json"), "auth": kwargs.get("auth")})
        return None

    monkeypatch.setattr("geoquipu_api.telemetry.httpx.post", _fake_post)
    record_agent_turn(
        turn_id="turn-123",
        model_name="google:gemini-3.5-flash-lite",
        tool_calls=2,
        guard_retries=0,
        guard_passed=True,
        latency_ms=145,
        usage={"input_tokens": 110, "output_tokens": 42},
        status="ok",
        tools_called=["search_semantic_catalog", "query_certified_metric"],
        disambiguated=True,
        blocked_calls=1,
        langfuse_cfg=("https://langfuse.example.test", "pk-test", "sk-test"),
    )
    deadline = time.monotonic() + 2.0
    while not posted and time.monotonic() < deadline:
        time.sleep(0.02)

    assert len(posted) == 1
    assert posted[0]["url"] == "https://langfuse.example.test/api/public/ingestion"
    payload_str = json.dumps(posted[0]["json"])
    assert "input" not in posted[0]["json"]["batch"][0]["body"]
    assert "quipubot.turn" in payload_str

    with _build_test_app() as client:
        prom = client.get("/metrics").text
    assert 'geoquipu_quipubot_turns_total{status="ok",guard_passed="true"} 1' in prom
    assert 'geoquipu_quipubot_tokens_total{direction="input"} 110' in prom
    assert 'geoquipu_quipubot_tokens_total{direction="output"} 42' in prom
    assert "geoquipu_quipubot_disambiguations_total 1" in prom
    assert "geoquipu_quipubot_blocked_total 1" in prom


def test_prod_infra_isolation_and_workflows_exist() -> None:
    caddyfile = (ROOT_DIR / "infra" / "caddy" / "Caddyfile").read_text(encoding="utf-8")
    compose_prod = (ROOT_DIR / "infra" / "compose" / "docker-compose.prod.yml").read_text(
        encoding="utf-8"
    )
    assert "flush_interval -1" in caddyfile
    assert "@external_metrics" in caddyfile
    assert "Content-Security-Policy" in caddyfile

    assert "ports:" in compose_prod
    # Solo Caddy publica ports:; web y backend usan expose interno sin secretos en frontend
    caddy_section, rest = compose_prod.split("\n  web:\n", maxsplit=1)
    assert "ports:" in caddy_section
    assert "ports:" not in rest
    web_section = rest.split("api:", maxsplit=1)[0]
    secret_vars = ("GOOGLE_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "CLICKHOUSE_PASSWORD")
    for secret_var in secret_vars:
        assert secret_var not in web_section

    workflows_dir = ROOT_DIR.parent / ".github" / "workflows"
    for wf_name in ("ci.yml", "agent-evals.yml", "e2e.yml", "release.yml", "data-release.yml"):
        assert (workflows_dir / wf_name).is_file()
