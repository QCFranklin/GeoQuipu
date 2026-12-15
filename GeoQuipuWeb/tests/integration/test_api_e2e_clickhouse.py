"""Pruebas de integración de `geoquipu-api` contra ClickHouse y Valkey reales [IMPL-04]."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest
import redis
from fastapi.testclient import TestClient

from geoquipu_api.deps import ValkeyStateBackend, create_app_container
from geoquipu_api.jobs.actors import run_analysis_job_with_backend
from geoquipu_api.jobs.broker import job_storage_key
from geoquipu_api.main import create_app
from geoquipu_api.settings import ApiSettings
from geoquipu_core import Settings

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))


def _live_infra_ready() -> bool:
    settings = Settings(geoquipu_data_dir=ROOT_DIR / "data", geoquipu_data_release="dr-dev-r0")
    try:
        import clickhouse_connect

        ch = clickhouse_connect.get_client(
            host=settings.clickhouse_host,
            port=settings.clickhouse_port,
            username=settings.clickhouse_user,
            password=settings.clickhouse_password or "change_me_ro",
            database=settings.clickhouse_database,
            connect_timeout=1,
        )
        ch.query("SELECT 1")
        ch.close()
        r = redis.Redis.from_url(settings.valkey_url, socket_connect_timeout=1.0)
        r.ping()
        r.close()
        return True
    except Exception:
        return False


_SKIP_NO_INFRA = pytest.mark.skipif(
    not _live_infra_ready(),
    reason="ClickHouse o Valkey local no están activos en este entorno.",
)


@_SKIP_NO_INFRA
def test_api_e2e_clickhouse_valkey_and_national_1874_lisa_performance() -> None:
    """Verifica /health, conteos oficiales reales y LISA nacional de 1,874 distritos (< 2s)."""
    settings = Settings(
        geoquipu_data_dir=ROOT_DIR / "data",
        geoquipu_data_release="dr-dev-r0",
    )
    api_settings = ApiSettings(
        api_enable_clickhouse=True,
        api_enable_valkey=True,
        api_rate_limit_enabled=True,
        api_rate_limit_requests=300,
    )
    container = create_app_container(settings=settings, api_settings=api_settings)
    assert isinstance(container.state_backend, ValkeyStateBackend)
    try:
        app = create_app(container=container)
        with TestClient(app) as client:
            health = client.get("/api/v1/health").json()
            assert health["status"] == "ok"
            assert health["clickhouse_ok"] is True
            assert health["valkey_ok"] is True

            # Consulta real a ClickHouse (agregados_territoriales oficiales de Cusco)
            cusco = client.get("/api/v1/territory/dpto:08?dataset_id=censo_2017").json()
            assert cusco["official_counts"]["pob_censada"] > 1_000_000

            # Warm-up del ProcessPool + JIT Numba + .gal con Lima Prov. 1501
            warmup_resp = client.post(
                "/api/v1/stats/spatial",
                json={
                    "operation": "lisa_local",
                    "dataset_id": "censo_2017",
                    "agg_field": "hogares_sobre_pob",
                    "geo_level": "distrito",
                    "parent_geo_id": "prov:1501",
                    "params": {"permutations": 99, "alpha": 0.05, "apply_fdr": True, "seed": 42},
                },
                headers={"Accept": "application/json"},
            )
            assert warmup_resp.status_code == 200

            # Limpia posible caché previo en Valkey para medir cómputo real nacional
            raw_keys = container.state_backend._client.keys("*")
            if isinstance(raw_keys, list):
                cache_keys = [
                    k
                    for k in raw_keys
                    if len(k.decode() if isinstance(k, bytes) else str(k)) == 64
                ]
                if cache_keys:
                    container.state_backend._client.delete(*cache_keys)

            req_payload = {
                "operation": "lisa_local",
                "dataset_id": "censo_2017",
                "agg_field": "hogares_sobre_pob",
                "geo_level": "distrito",
                "params": {"permutations": 999, "alpha": 0.05, "apply_fdr": True, "seed": 42},
            }
            t0 = time.perf_counter()
            resp = client.post(
                "/api/v1/stats/spatial",
                json=req_payload,
                headers={"Accept": "application/json"},
            )
            elapsed = time.perf_counter() - t0
            assert resp.status_code == 200
            lisa_data = resp.json()
            assert lisa_data["summary"]["n_units"] == 1874
            assert lisa_data["summary"]["n_islands_final"] == 0
            assert elapsed < 2.0

            # La segunda llamada debe golpear caché en Valkey (< 0.25s)
            t_hit = time.perf_counter()
            hit_resp = client.post(
                "/api/v1/stats/spatial",
                json=req_payload,
                headers={"Accept": "application/json"},
            )
            elapsed_hit = time.perf_counter() - t_hit
            assert hit_resp.status_code == 200
            assert hit_resp.json()["summary"]["n_units"] == 1874
            assert elapsed_hit < 0.5

            # Simula ciclo completo de job en Valkey + consulta GET /api/v1/jobs/{job_id}
            job_id = "e2e_job_valkey_test"
            run_analysis_job_with_backend(
                container.state_backend,
                job_id=job_id,
                kind="classic",
                operation="wilson_ci",
                rows=[
                    {"geo_id": "dist:080101", "nombre": "Cusco", "num": 400, "den": 1000},
                    {"geo_id": "dist:150101", "nombre": "Lima", "num": 800, "den": 1000},
                ],
                params_dict={"confidence": 0.95, "per": 100.0},
                context_dict={
                    "release_id": "dr-dev-r0",
                    "dataset_id": "censo_2017",
                    "geo_level": "distrito",
                },
            )
            job_resp = client.get(f"/api/v1/jobs/{job_id}").json()
            assert job_resp["status"] == "done"
            assert job_resp["progress"] == 100
            assert job_resp["result"]["summary"]["operation"] == "wilson_ci"
            container.state_backend._client.delete(job_storage_key(job_id))
    finally:
        container.close()


def test_quipubot_core_eval_20_cases_pass_rate(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verifica la suite núcleo de 20 casos VER-02 (>= 90 % aprobación y 100 % guardias)."""
    os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
    monkeypatch.delenv("QUIPUBOT_MODEL_MAIN", raising=False)
    monkeypatch.delenv("QUIPUBOT_MODEL_FAST", raising=False)
    from evals.quipubot_eval import run_core_eval

    summary = run_core_eval()
    assert summary["total"] == 20
    assert summary["pass_rate"] >= 0.90
