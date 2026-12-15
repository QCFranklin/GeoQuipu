"""Prueba reproducible de carga y concurrencia HTTP [RNF-02, RNF-04, VER-01 §4]."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx

ROOT_DIR = Path(__file__).resolve().parents[1]


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, round((pct / 100.0) * (len(ordered) - 1))))
    return round(ordered[idx], 2)


def _wait_for_api(base_url: str, timeout_s: float = 30.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    with httpx.Client(timeout=5.0) as client:
        while time.monotonic() < deadline:
            try:
                resp = client.get(f"{base_url}/api/v1/health")
                if resp.status_code == 200:
                    return dict(resp.json())
            except Exception:
                pass
            time.sleep(0.25)
    raise RuntimeError(f"La API no respondió dentro de {timeout_s}s en {base_url}.")


def _run_virtual_user(
    base_url: str,
    rounds: int,
) -> tuple[dict[str, list[float]], list[str]]:
    indicator_payload = {
        "dataset_id": "censo_2017",
        "metric_id": "pob_analfabetismo_15mas",
        "geo_level": "distrito",
        "mode": "aggregated",
    }
    classic_payload = {
        "operation": "wilson_ci",
        "dataset_id": "censo_2017",
        "agg_ratio": "hogares_sobre_pob",
        "geo_level": "departamento",
    }
    tasks_spec: list[tuple[str, str, str, dict[str, Any] | None]] = [
        ("health", "GET", f"{base_url}/api/v1/health", None),
        ("catalog_metrics", "GET", f"{base_url}/api/v1/catalog/metrics", None),
        (
            "territory_resolve",
            "GET",
            f"{base_url}/api/v1/territory/resolve?q=Cusco&dataset_id=censo_2025",
            None,
        ),
        (
            "territory_profile",
            "GET",
            f"{base_url}/api/v1/territory/dpto:08?dataset_id=censo_2025",
            None,
        ),
        ("query_indicator", "POST", f"{base_url}/api/v1/query/indicator", indicator_payload),
        ("stats_classic", "POST", f"{base_url}/api/v1/stats/classic", classic_payload),
    ]

    latencies: dict[str, list[float]] = defaultdict(list)
    errors: list[str] = []
    with httpx.Client(timeout=15.0) as client:
        for _ in range(rounds):
            for name, method, url, body in tasks_spec:
                t0 = time.perf_counter()
                try:
                    resp = client.get(url) if method == "GET" else client.post(url, json=body)
                    ms = (time.perf_counter() - t0) * 1000.0
                    latencies[name].append(ms)
                    if resp.status_code >= 400:
                        errors.append(f"{name}:{resp.status_code}")
                except Exception as exc:
                    latencies[name].append((time.perf_counter() - t0) * 1000.0)
                    errors.append(f"{name}:{type(exc).__name__}:{exc}")
    return latencies, errors


def run_load_suite(*, base_url: str, concurrency: int, rounds: int) -> dict[str, Any]:
    health_before = _wait_for_api(base_url)

    # Pre-calentamiento completo (incluyendo ProcessPool para `stats_classic`) antes del baseline
    with httpx.Client(timeout=20.0) as client:
        warm_ind = client.post(
            f"{base_url}/api/v1/query/indicator",
            json={
                "dataset_id": "censo_2017",
                "metric_id": "pob_analfabetismo_15mas",
                "geo_level": "distrito",
                "mode": "aggregated",
            },
        )
        if warm_ind.status_code != 200:
            raise RuntimeError(f"Warmup `/query/indicator` falló con HTTP {warm_ind.status_code}")
        warm_cls = client.post(
            f"{base_url}/api/v1/stats/classic",
            json={
                "operation": "wilson_ci",
                "dataset_id": "censo_2017",
                "agg_ratio": "hogares_sobre_pob",
                "geo_level": "departamento",
            },
        )
        if warm_cls.status_code != 200:
            raise RuntimeError(f"Warmup `/stats/classic` falló con HTTP {warm_cls.status_code}")
        client.get(f"{base_url}/api/v1/territory/resolve?q=Cusco&dataset_id=censo_2025")
        client.get(f"{base_url}/api/v1/territory/dpto:08?dataset_id=censo_2025")

    baseline_latencies, baseline_errors = _run_virtual_user(base_url, 2)

    latencies: dict[str, list[float]] = defaultdict(list)
    errors: list[str] = list(baseline_errors)
    t_start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        results = list(pool.map(lambda _: _run_virtual_user(base_url, rounds), range(concurrency)))
    wall_s = round(time.perf_counter() - t_start, 3)

    for user_latencies, user_errors in results:
        for k, vals in user_latencies.items():
            latencies[k].extend(vals)
        errors.extend(user_errors)

    with httpx.Client(timeout=10.0) as metrics_client:
        metrics_resp = metrics_client.get(f"{base_url}/metrics")
        metrics_lines = metrics_resp.text.splitlines() if metrics_resp.status_code == 200 else []

    total_requests = sum(len(v) for v in latencies.values())
    baseline_stats = {
        name: {
            "count": len(vals),
            "p95_ms": _percentile(vals, 95.0),
        }
        for name, vals in sorted(baseline_latencies.items())
    }
    endpoint_stats = {
        name: {
            "count": len(vals),
            "p50_ms": _percentile(vals, 50.0),
            "p95_ms": _percentile(vals, 95.0),
            "p99_ms": _percentile(vals, 99.0),
            "max_ms": round(max(vals), 2) if vals else 0.0,
        }
        for name, vals in sorted(latencies.items())
    }
    cache_lines = [
        line
        for line in metrics_lines
        if line.startswith("geoquipu_cache_events_total")
        or line.startswith("geoquipu_process_resident_memory_bytes")
        or line.startswith("geoquipu_http_request_duration_ms_sum")
        or line.startswith("geoquipu_http_request_duration_ms_count")
    ]
    return {
        "base_url": base_url,
        "health_before": health_before,
        "concurrency": concurrency,
        "rounds_per_user": rounds,
        "total_requests": total_requests,
        "wall_seconds": wall_s,
        "throughput_rps": round(total_requests / wall_s, 1) if wall_s > 0 else 0.0,
        "error_count": len(errors),
        "errors_sample": errors[:10],
        "baseline_single_user": baseline_stats,
        "endpoints": endpoint_stats,
        "prometheus_excerpt": cache_lines,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark RNF-02 y RNF-04 de GeoQuipu API")
    parser.add_argument("--base-url", default="", help="URL base existente (opcional)")
    parser.add_argument(
        "--concurrency", type=int, default=50, help="Usuarios virtuales concurrentes"
    )
    parser.add_argument("--rounds", type=int, default=4, help="Iteraciones por usuario virtual")
    args = parser.parse_args()

    proc: subprocess.Popen[str] | None = None
    log_handle: Any = None
    log_path: Path | None = None
    base_url = args.base_url.strip().rstrip("/")
    try:
        if not base_url:
            port = _find_free_port()
            base_url = f"http://127.0.0.1:{port}"
            env = os.environ.copy()
            # Desactiva el tope por IP única de loopback al medir capacidad agregada de 50 usuarios
            env["API_RATE_LIMIT_ENABLED"] = "false"
            with tempfile.NamedTemporaryFile(
                mode="w+", encoding="utf-8", prefix="geoquipu_load_", suffix=".log", delete=False
            ) as tmp:
                log_path = Path(tmp.name)
            log_handle = log_path.open("w", encoding="utf-8")
            proc = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "geoquipu_api.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                    "--log-level",
                    "warning",
                    "--no-access-log",
                ],
                cwd=str(ROOT_DIR),
                env=env,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                text=True,
            )

        try:
            report = run_load_suite(
                base_url=base_url,
                concurrency=args.concurrency,
                rounds=args.rounds,
            )
        except Exception:
            if log_path is not None and log_path.is_file():
                sys.stderr.write(log_path.read_text(encoding="utf-8", errors="replace")[-3000:])
            raise
        print(json.dumps(report, indent=2, ensure_ascii=False))
        indicator_p95 = float(report["endpoints"]["query_indicator"]["p95_ms"])
        if report["error_count"] > 0:
            return 1
        if indicator_p95 >= 300.0:
            return 2
        return 0
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3)
        if log_handle is not None:
            log_handle.close()
        if log_path is not None and log_path.is_file():
            with contextlib.suppress(OSError):
                log_path.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
