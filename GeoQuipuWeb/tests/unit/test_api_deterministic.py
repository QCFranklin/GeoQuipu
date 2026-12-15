"""Pruebas unitarias y de contrato REST deterministas de `geoquipu-api` [SPEC-03, IMPL-04]."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pyarrow.ipc as pa_ipc
import pytest
from fastapi.testclient import TestClient

from geoquipu_api.deps import AppContainer, InMemoryStateBackend, create_app_container
from geoquipu_api.main import create_app
from geoquipu_api.services import execute_safe_sql
from geoquipu_api.settings import ApiSettings
from geoquipu_core import AnalysisPreconditionFailedError, Settings

ROOT_DIR = Path(__file__).resolve().parents[2]


class _FakeClickHouseResult:
    def __init__(self, rows: list[tuple[Any, ...]], cols: list[str] | None = None) -> None:
        self.result_rows = rows
        self.column_names = cols or ["geo_id", "parent_geo_id", "num", "den", "n_excluded"]


class _UnitClickHouseClient:
    """Doble de ClickHouse para verificar SQLGlot, Arrow IPC y comparaciones sin contenedor."""

    def __init__(self) -> None:
        self.queries: list[str] = []

    def query(self, sql: str, parameters: dict[str, Any] | None = None) -> _FakeClickHouseResult:
        self.queries.append(sql)
        sql_low = sql.lower()
        if sql.strip().upper() == "SELECT 1":
            return _FakeClickHouseResult([(1,)], ["1"])
        if "from ubigeo_crosswalk" in sql_low:
            return _FakeClickHouseResult([], ["crosswalk_id"])
        if "from agregados_territoriales" in sql_low:
            if "pob_censada, hogares, viviendas_empadronadas" in sql_low:
                return _FakeClickHouseResult([(1205527, 320100, 390400, "oficial")])
            if "order by geo_id" in sql_low:
                rows = [
                    (f"dist:1501{idx:02d}", "prov:1501", float(5000 + idx * 10), float(15000 + idx))
                    for idx in range(1, 36)
                ]
                cols = ["geo_id", "parent_geo_id", "num_val", "den_val"]
                return _FakeClickHouseResult(rows, cols)
            return _FakeClickHouseResult([(1000, 300)], ["pob_censada", "hogares"])
        if "pob_analfabetismo_15mas" in sql_low:
            if "'censo_2017'" in sql_low:
                return _FakeClickHouseResult(
                    [
                        ("dist:150101", "prov:1501", 6500.0, 210000.0, 120),
                        ("dist:150122", "prov:1501", 820.0, 82000.0, 45),
                        ("dist:080101", "prov:0801", 1900.0, 48000.0, 20),
                        ("dist:080102", "prov:0801", 3.0, 7.0, 1),
                    ]
                )
            return _FakeClickHouseResult(
                [
                    ("dist:150101", "prov:1501", 5100.0, 225000.0, 90),
                    ("dist:150122", "prov:1501", 700.0, 86000.0, 35),
                    ("dist:080101", "prov:0801", 1500.0, 51000.0, 15),
                ]
            )
        if "viv_agua_red_publica" in sql_low:
            return _FakeClickHouseResult(
                [
                    ("dist:150101", "prov:1501", 72000.0, 75000.0, 200),
                    ("dist:150122", "prov:1501", 38000.0, 39000.0, 50),
                ]
            )
        return _FakeClickHouseResult([])

    def close(self) -> None:
        return None


def _build_test_container(
    *,
    sql_fallback: bool = False,
    rate_limit_enabled: bool = False,
    rate_limit_requests: int = 120,
    ch_client: _UnitClickHouseClient | None = None,
) -> AppContainer:
    settings = Settings(
        geoquipu_data_dir=ROOT_DIR / "data",
        geoquipu_data_release="dr-dev-r0",
        quipubot_sql_fallback=sql_fallback,
    )
    api_settings = ApiSettings(
        api_enable_clickhouse=False,
        api_enable_valkey=False,
        api_rate_limit_enabled=rate_limit_enabled,
        api_rate_limit_requests=rate_limit_requests,
        api_max_request_bytes=1_048_576,
    )
    return create_app_container(
        settings=settings,
        api_settings=api_settings,
        clickhouse_client=ch_client or _UnitClickHouseClient(),
        state_backend=InMemoryStateBackend(),
    )


def test_catalog_and_territory_endpoints() -> None:
    container = _build_test_container()
    try:
        app = create_app(container=container)
        with TestClient(app) as client:
            h = client.get("/api/v1/health")
            assert h.status_code == 200
            assert h.json()["release_id"] == "dr-dev-r0"

            spec = client.get("/api/v1/openapi.json")
            assert spec.status_code == 200
            assert "/api/v1/query/indicator" in spec.json()["paths"]

            datasets = client.get("/api/v1/catalog/datasets").json()
            assert {d["dataset_id"] for d in datasets} >= {"censo_2017", "censo_2025"}

            metrics = client.get("/api/v1/catalog/metrics?comparable_con=censo_2025").json()
            assert all(m["comparabilidad"] != "no_comparable" for m in metrics)

            detail = client.get("/api/v1/catalog/metrics/pob_con_discapacidad").json()
            assert detail["comparabilidad"] == "no_comparable"

            note = client.get("/api/v1/catalog/methodology?metric_id=viv_agua_red_publica").json()
            assert "viv_agua_red_publica" in note["markdown"]

            miss = client.get("/api/v1/catalog/metrics/no_existe_xyz")
            assert miss.status_code == 404
            assert miss.headers["content-type"].startswith("application/problem+json")
            assert miss.json()["code"] == "METRIC_NOT_FOUND"

            amb = client.get("/api/v1/territory/resolve?q=Miraflores").json()
            assert amb["ambiguous"] is True
            assert len(amb["candidates"]) >= 2

            exact = client.get("/api/v1/territory/resolve?q=150101").json()
            assert exact["ambiguous"] is False
            assert exact["selected_geo_id"] == "dist:150101"

            profile = client.get("/api/v1/territory/dpto:08").json()
            assert profile["territory"]["nombre"] == "Cusco"
            assert profile["provenance"]["metric_id"] == "conteos_oficiales_territorio"
    finally:
        container.close()


def test_query_indicator_arrow_and_json_plus_intercensal_block() -> None:
    ch = _UnitClickHouseClient()
    container = _build_test_container(ch_client=ch)
    try:
        app = create_app(container=container)
        with TestClient(app) as client:
            payload = {
                "dataset_id": "censo_2017",
                "metric_id": "pob_analfabetismo_15mas",
                "geo_level": "distrito",
                "methods": ["wilson_ci", "empirical_bayes"],
            }
            # Respuesta por defecto: Apache Arrow IPC con envelope de procedencia
            arrow_resp = client.post("/api/v1/query/indicator", json=payload)
            assert arrow_resp.status_code == 200
            assert arrow_resp.headers["content-type"].startswith(
                "application/vnd.apache.arrow.stream"
            )
            reader = pa_ipc.open_stream(io.BytesIO(arrow_resp.content))
            table = reader.read_all()
            assert table.num_rows == 4
            envelope = json.loads(table.schema.metadata[b"geoquipu:envelope"].decode("utf-8"))
            assert envelope["provenance"]["metric_id"] == "pob_analfabetismo_15mas"

            # Segunda llamada en JSON debe devolver métricas y golpear caché sin volver a SQL
            queries_before = len(ch.queries)
            json_resp = client.post(
                "/api/v1/query/indicator",
                json=payload,
                headers={"Accept": "application/json"},
            )
            assert json_resp.status_code == 200
            data = json_resp.json()
            assert len(ch.queries) == queries_before
            suppressed_rows = [r for r in data["rows"] if r["suppressed"]]
            assert len(suppressed_rows) == 1
            assert suppressed_rows[0]["geo_id"] == "dist:080102"
            assert any(r["eb_value"] is not None for r in data["rows"] if not r["suppressed"])

            # Comparación intercensal válida (Arrow IPC y JSON)
            inter_arrow = client.post(
                "/api/v1/query/intercensal",
                json={"metric_canonical_id": "pob_analfabetismo_15mas", "geo_level": "distrito"},
            )
            assert inter_arrow.status_code == 200
            assert inter_arrow.headers["content-type"].startswith(
                "application/vnd.apache.arrow.stream"
            )
            inter_json = client.post(
                "/api/v1/query/intercensal",
                json={"metric_canonical_id": "pob_analfabetismo_15mas", "geo_level": "distrito"},
                headers={"Accept": "application/json"},
            ).json()
            assert inter_json["comparability"] == "exacta"
            assert len(inter_json["rows"]) >= 2

            # Métrica no comparable bloqueada con RFC 9457
            blocked = client.post(
                "/api/v1/query/intercensal",
                json={"metric_canonical_id": "pob_con_discapacidad", "geo_level": "distrito"},
                headers={"Accept": "application/json"},
            )
            assert blocked.status_code == 422
            assert blocked.json()["code"] == "METRIC_NOT_COMPARABLE"
    finally:
        container.close()


def test_stats_classic_spatial_and_forced_job_flow() -> None:
    container = _build_test_container()
    try:
        app = create_app(container=container)
        with TestClient(app) as client:
            classic_rows = [
                {"geo_id": f"dist:1501{i:02d}", "nombre": f"Dist {i}", "num": 100 + i, "den": 1000}
                for i in range(1, 36)
            ]
            c_resp = client.post(
                "/api/v1/stats/classic",
                json={"operation": "wilson_ci", "rows": classic_rows, "params": {"per": 100.0}},
                headers={"Accept": "application/json"},
            )
            assert c_resp.status_code == 200
            assert c_resp.json()["summary"]["operation"] == "wilson_ci"

            spatial_rows = [
                {
                    "geo_id": f"u_{i:02d}",
                    "nombre": f"Unit {i}",
                    "value": float(i),
                    "lon": -77.0 + (i % 6) * 0.05,
                    "lat": -12.0 - (i // 6) * 0.05,
                }
                for i in range(36)
            ]
            s_resp = client.post(
                "/api/v1/stats/spatial",
                json={
                    "operation": "lisa_local",
                    "rows": spatial_rows,
                    "params": {
                        "weights": {"type": "knn", "k": 4},
                        "permutations": 199,
                        "seed": 42,
                    },
                },
                headers={"Accept": "application/json"},
            )
            assert s_resp.status_code == 200
            assert s_resp.json()["summary"]["apply_fdr"] is True

            # Flujo HTTP 202 + GET /jobs/{job_id}
            queued = client.post(
                "/api/v1/stats/spatial",
                json={
                    "operation": "moran_global",
                    "rows": spatial_rows,
                    "params": {"weights": {"type": "knn", "k": 4}, "permutations": 199},
                    "force_job": True,
                },
            )
            assert queued.status_code == 202
            job_id = queued.json()["job_id"]

            status = client.get(f"/api/v1/jobs/{job_id}")
            assert status.status_code == 200
            assert status.json()["status"] == "done"
            assert status.json()["result"]["summary"]["operation"] == "moran_global"
    finally:
        container.close()


def test_security_middlewares_and_sql_fallback_gate() -> None:
    container = _build_test_container(
        sql_fallback=False,
        rate_limit_enabled=True,
        rate_limit_requests=2,
    )
    try:
        with pytest.raises(AnalysisPreconditionFailedError):
            execute_safe_sql(container, "SELECT count() FROM agregados_territoriales")

        app = create_app(container=container)
        with TestClient(app) as client:
            big_payload = {"operation": "wilson_ci", "rows": [{"geo_id": "x" * 1_100_000}]}
            too_big = client.post("/api/v1/stats/classic", json=big_payload)
            assert too_big.status_code == 413
            assert too_big.json()["code"] == "ANALYSIS_TOO_LARGE"

            # Rate limit: 2 permitidos, el 3ro devuelve 429 RATE_LIMITED
            assert client.get("/api/v1/catalog/datasets").status_code == 200
            assert client.get("/api/v1/catalog/datasets").status_code == 200
            limited = client.get("/api/v1/catalog/datasets")
            assert limited.status_code == 429
            assert limited.json()["code"] == "RATE_LIMITED"
    finally:
        container.close()

    # Con respaldo SQL habilitado explícitamente, AST bloquea DROP/tablas no permitidas
    container_sql = _build_test_container(sql_fallback=True)
    try:
        with pytest.raises(AnalysisPreconditionFailedError):
            execute_safe_sql(container_sql, "DROP TABLE personas_flat")
        with pytest.raises(AnalysisPreconditionFailedError):
            execute_safe_sql(container_sql, "SELECT * FROM personas_flat LIMIT 10")
        ok = execute_safe_sql(
            container_sql,
            "SELECT pob_censada, hogares FROM agregados_territoriales LIMIT 9000",
        )
        assert "LIMIT 500" in ok["sql"]
        assert len(ok["rows"]) == 1
    finally:
        container_sql.close()


def test_assets_pmtiles_range_and_web_parquet() -> None:
    container = _build_test_container()
    try:
        app = create_app(container=container)
        with TestClient(app) as client:
            head_range = client.get(
                "/api/v1/assets/tiles/censo_2017.pmtiles",
                headers={"Range": "bytes=0-6"},
            )
            assert head_range.status_code == 206
            assert head_range.content == b"PMTiles"
            assert head_range.headers.get("accept-ranges") == "bytes"

            parquet_resp = client.get(
                "/api/v1/assets/web/censo_2017_agregados_departamento.parquet"
            )
            assert parquet_resp.status_code == 200
            assert parquet_resp.content[:4] == b"PAR1"

            bad_traversal = client.get("/api/v1/assets/tiles/..%2Fcenso_2017.pmtiles")
            assert bad_traversal.status_code == 404

            bad_ext = client.get("/api/v1/assets/web/secret.txt")
            assert bad_ext.status_code == 404
    finally:
        container.close()
