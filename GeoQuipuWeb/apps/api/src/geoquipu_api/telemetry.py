"""Observabilidad OpenTelemetry, Langfuse opcional, Prometheus y `structlog` JSON [OPS-02]."""

from __future__ import annotations

import ctypes
import logging
import os
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

import httpx
import structlog
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import Tracer

_CONFIGURED = False
_OTLP_CONFIGURED_ENDPOINT = ""

_DURATION_BUCKETS_MS: tuple[float, ...] = (
    10.0,
    25.0,
    50.0,
    100.0,
    200.0,
    300.0,
    500.0,
    1000.0,
    2500.0,
    5000.0,
)


def _process_resident_memory_bytes() -> int:
    """Obtiene memoria residente (RSS) del proceso actual sin dependencias externas."""
    status_file = Path("/proc/self/status")
    if status_file.is_file():
        try:
            for line in status_file.read_text(encoding="ascii").splitlines():
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) * 1024
        except Exception:
            return 0

    if os.name == "nt":
        try:

            class _ProcessMemoryCounters(ctypes.Structure):
                _fields_ = [
                    ("cb", ctypes.c_ulong),
                    ("PageFaultCount", ctypes.c_ulong),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            counters = _ProcessMemoryCounters()
            counters.cb = ctypes.sizeof(counters)
            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            kernel32.GetCurrentProcess.restype = ctypes.c_void_p
            pmi = getattr(kernel32, "K32GetProcessMemoryInfo", None) or (
                ctypes.windll.psapi.GetProcessMemoryInfo  # type: ignore[attr-defined]
            )
            pmi.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
            pmi.restype = ctypes.c_int
            handle = kernel32.GetCurrentProcess()
            if pmi(handle, ctypes.byref(counters), counters.cb):
                return int(counters.WorkingSetSize)
        except Exception:
            return 0
    return 0


class MetricsRegistry:
    """Registro en memoria para exposición OpenMetrics/Prometheus en `/metrics` [OPS-02 §1.1]."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self._http_requests: dict[tuple[str, str, str], int] = {}
            self._http_dur_buckets: dict[str, list[int]] = {}
            self._http_dur_sum: dict[str, float] = {}
            self._http_dur_count: dict[str, int] = {}
            self._cache_events: dict[str, int] = {"hit": 0, "miss": 0}
            self._agent_turns: dict[tuple[str, str], int] = {}
            self._agent_tokens: dict[str, int] = {"input": 0, "output": 0}
            self._agent_tool_calls: dict[str, int] = {}
            self._agent_guard_failures = 0
            self._agent_disambiguations = 0
            self._agent_blocked = 0

    def record_http(self, method: str, route: str, status_code: int, duration_ms: float) -> None:
        with self._lock:
            key = (method.upper(), route, str(status_code))
            self._http_requests[key] = self._http_requests.get(key, 0) + 1

            buckets = self._http_dur_buckets.get(route)
            if buckets is None:
                buckets = [0] * (len(_DURATION_BUCKETS_MS) + 1)
                self._http_dur_buckets[route] = buckets
            for idx, bound in enumerate(_DURATION_BUCKETS_MS):
                if duration_ms <= bound:
                    buckets[idx] += 1
            buckets[-1] += 1
            self._http_dur_sum[route] = self._http_dur_sum.get(route, 0.0) + max(0.0, duration_ms)
            self._http_dur_count[route] = self._http_dur_count.get(route, 0) + 1

    def record_cache(self, result: Literal["hit", "miss"]) -> None:
        with self._lock:
            self._cache_events[result] = self._cache_events.get(result, 0) + 1

    def record_agent(
        self,
        *,
        status: str,
        guard_passed: bool,
        tokens_in: int,
        tokens_out: int,
        tools_called: Sequence[str],
        disambiguated: bool,
        blocked_calls: int,
    ) -> None:
        with self._lock:
            key = (status, "true" if guard_passed else "false")
            self._agent_turns[key] = self._agent_turns.get(key, 0) + 1
            self._agent_tokens["input"] += max(0, tokens_in)
            self._agent_tokens["output"] += max(0, tokens_out)
            if not guard_passed:
                self._agent_guard_failures += 1
            if disambiguated:
                self._agent_disambiguations += 1
            self._agent_blocked += max(0, blocked_calls)
            for tool in tools_called:
                self._agent_tool_calls[tool] = self._agent_tool_calls.get(tool, 0) + 1

    def render_prometheus(self) -> str:
        lines: list[str] = []
        with self._lock:
            lines.extend(
                [
                    "# HELP geoquipu_http_requests_total Total HTTP por método, ruta y estado.",
                    "# TYPE geoquipu_http_requests_total counter",
                ]
            )
            for (method, route, status), val in sorted(self._http_requests.items()):
                lines.append(
                    "geoquipu_http_requests_total"
                    f'{{method="{method}",route="{route}",status="{status}"}} {val}'
                )

            lines.extend(
                [
                    "# HELP geoquipu_http_request_duration_ms Latencia HTTP por ruta (ms).",
                    "# TYPE geoquipu_http_request_duration_ms histogram",
                ]
            )
            for route in sorted(self._http_dur_buckets):
                counts = self._http_dur_buckets[route]
                for idx, bound in enumerate(_DURATION_BUCKETS_MS):
                    le = int(bound) if bound.is_integer() else bound
                    lines.append(
                        "geoquipu_http_request_duration_ms_bucket"
                        f'{{route="{route}",le="{le}"}} {counts[idx]}'
                    )
                lines.append(
                    "geoquipu_http_request_duration_ms_bucket"
                    f'{{route="{route}",le="+Inf"}} {counts[-1]}'
                )
                lines.append(
                    "geoquipu_http_request_duration_ms_sum"
                    f'{{route="{route}"}} {self._http_dur_sum[route]:.3f}'
                )
                lines.append(
                    "geoquipu_http_request_duration_ms_count"
                    f'{{route="{route}"}} {self._http_dur_count[route]}'
                )

            lines.extend(
                [
                    "# HELP geoquipu_cache_events_total Aciertos y fallos de caché analítica.",
                    "# TYPE geoquipu_cache_events_total counter",
                ]
            )
            for res, val in sorted(self._cache_events.items()):
                lines.append(f'geoquipu_cache_events_total{{result="{res}"}} {val}')

            lines.extend(
                [
                    "# HELP geoquipu_quipubot_turns_total Turnos de QuipuBot por estado y guardia.",
                    "# TYPE geoquipu_quipubot_turns_total counter",
                ]
            )
            for (status, gp), val in sorted(self._agent_turns.items()):
                lines.append(
                    "geoquipu_quipubot_turns_total"
                    f'{{status="{status}",guard_passed="{gp}"}} {val}'
                )

            lines.extend(
                [
                    "# HELP geoquipu_quipubot_tokens_total Tokens consumidos por QuipuBot.",
                    "# TYPE geoquipu_quipubot_tokens_total counter",
                ]
            )
            for direction, val in sorted(self._agent_tokens.items()):
                lines.append(f'geoquipu_quipubot_tokens_total{{direction="{direction}"}} {val}')

            lines.extend(
                [
                    "# HELP geoquipu_quipubot_guard_failures_total Fallos de guardia numérica.",
                    "# TYPE geoquipu_quipubot_guard_failures_total counter",
                    f"geoquipu_quipubot_guard_failures_total {self._agent_guard_failures}",
                    "# HELP geoquipu_quipubot_disambiguations_total Turnos con desambiguación.",
                    "# TYPE geoquipu_quipubot_disambiguations_total counter",
                    f"geoquipu_quipubot_disambiguations_total {self._agent_disambiguations}",
                    "# HELP geoquipu_quipubot_blocked_total Llamadas bloqueadas por regla.",
                    "# TYPE geoquipu_quipubot_blocked_total counter",
                    f"geoquipu_quipubot_blocked_total {self._agent_blocked}",
                    "# HELP geoquipu_quipubot_tool_calls_total Invocaciones de herramientas.",
                    "# TYPE geoquipu_quipubot_tool_calls_total counter",
                ]
            )
            for tool, val in sorted(self._agent_tool_calls.items()):
                lines.append(f'geoquipu_quipubot_tool_calls_total{{tool="{tool}"}} {val}')

            lines.extend(
                [
                    "# HELP geoquipu_process_resident_memory_bytes RSS del proceso API (bytes).",
                    "# TYPE geoquipu_process_resident_memory_bytes gauge",
                    f"geoquipu_process_resident_memory_bytes {_process_resident_memory_bytes()}",
                ]
            )
        return "\n".join(lines) + "\n"


_REGISTRY = MetricsRegistry()


def get_metrics_registry() -> MetricsRegistry:
    """Devuelve el registro global de métricas Prometheus de GeoQuipu."""
    return _REGISTRY


def record_http_request(method: str, route: str, status_code: int, duration_ms: float) -> None:
    """Registra una solicitud HTTP en métricas operativas."""
    _REGISTRY.record_http(method, route, status_code, duration_ms)


def record_cache_event(result: Literal["hit", "miss"]) -> None:
    """Registra un acierto (`hit`) o fallo (`miss`) de caché."""
    _REGISTRY.record_cache(result)


def render_prometheus_metrics() -> str:
    """Renderiza métricas en formato texto Prometheus 0.0.4."""
    return _REGISTRY.render_prometheus()


def configure_telemetry(otlp_endpoint: str = "") -> None:
    """Inicializa `structlog` JSON y exportador OTLP OpenTelemetry opcional sin PII."""
    global _CONFIGURED, _OTLP_CONFIGURED_ENDPOINT
    if not _CONFIGURED:
        structlog.configure(
            processors=[
                structlog.contextvars.merge_contextvars,
                structlog.processors.TimeStamper(fmt="iso"),
                structlog.processors.add_log_level,
                structlog.processors.JSONRenderer(),
            ],
            wrapper_class=structlog.make_filtering_bound_logger(logging.INFO),
            cache_logger_on_first_use=True,
        )
        _CONFIGURED = True

    endpoint = (otlp_endpoint or os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "")).strip()
    if endpoint and endpoint != _OTLP_CONFIGURED_ENDPOINT:
        try:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

            provider = TracerProvider(resource=Resource.create({"service.name": "geoquipu-api"}))
            provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
            trace.set_tracer_provider(provider)
            _OTLP_CONFIGURED_ENDPOINT = endpoint
        except Exception as exc:
            structlog.get_logger("geoquipu.telemetry").warning(
                "otel_otlp_exporter_disabled",
                error=str(exc),
            )


def get_logger(name: str = "geoquipu.api") -> Any:
    """Devuelve un logger estructurado listo para emitir JSON."""
    configure_telemetry()
    return structlog.get_logger(name)


def get_tracer(name: str = "geoquipu.api") -> Tracer:
    """Obtiene el tracer OpenTelemetry de GeoQuipu."""
    return trace.get_tracer(name)


def _emit_langfuse_ingestion(
    *,
    host: str,
    public_key: str,
    secret_key: str,
    payload: dict[str, Any],
) -> None:
    """Envía metadatos de turno LLM (sin PII) al endpoint `/api/public/ingestion` de Langfuse."""
    base = host.rstrip("/")
    try:
        httpx.post(
            f"{base}/api/public/ingestion",
            auth=(public_key, secret_key),
            json={
                "batch": [
                    {
                        "id": uuid4().hex,
                        "type": "trace-create",
                        "body": payload,
                    }
                ]
            },
            timeout=2.0,
        )
    except Exception:
        return None


def record_agent_turn(
    *,
    turn_id: str,
    model_name: str,
    tool_calls: int,
    guard_retries: int,
    guard_passed: bool,
    latency_ms: int,
    usage: dict[str, int] | None = None,
    status: str = "ok",
    tools_called: Sequence[str] | None = None,
    disambiguated: bool = False,
    blocked_calls: int = 0,
    langfuse_cfg: tuple[str, str, str] | None = None,
) -> None:
    """Registra métricas operativas de un turno de QuipuBot en OTel, Prometheus, JSON y Langfuse."""
    logger = get_logger("geoquipu.quipubot")
    tracer = get_tracer("geoquipu.quipubot")
    tokens_in = int((usage or {}).get("input_tokens", 0) or 0)
    tokens_out = int((usage or {}).get("output_tokens", 0) or 0)
    _REGISTRY.record_agent(
        status=status,
        guard_passed=guard_passed,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        tools_called=list(tools_called or ()),
        disambiguated=disambiguated,
        blocked_calls=blocked_calls,
    )

    with tracer.start_as_current_span("quipubot.turn") as span:
        span.set_attribute("quipubot.turn_id", turn_id)
        span.set_attribute("quipubot.model", model_name)
        span.set_attribute("quipubot.status", status)
        span.set_attribute("quipubot.tool_calls", tool_calls)
        span.set_attribute("quipubot.guard_retries", guard_retries)
        span.set_attribute("quipubot.guard_passed", guard_passed)
        span.set_attribute("quipubot.disambiguated", disambiguated)
        span.set_attribute("quipubot.blocked_calls", blocked_calls)
        span.set_attribute("quipubot.latency_ms", latency_ms)
        if usage:
            for k, v in usage.items():
                span.set_attribute(f"quipubot.usage.{k}", int(v))

    logger.info(
        "quipubot_turn",
        turn_id=turn_id,
        model=model_name,
        status=status,
        tool_calls=tool_calls,
        guard_retries=guard_retries,
        guard_passed=guard_passed,
        disambiguated=disambiguated,
        blocked_calls=blocked_calls,
        latency_ms=latency_ms,
        usage=usage or {},
    )

    if langfuse_cfg and all(langfuse_cfg):
        host, pub, sec = langfuse_cfg
        thread = threading.Thread(
            target=_emit_langfuse_ingestion,
            kwargs={
                "host": host,
                "public_key": pub,
                "secret_key": sec,
                "payload": {
                    "id": turn_id,
                    "name": "quipubot.turn",
                    "metadata": {
                        "model": model_name,
                        "status": status,
                        "tool_calls": tool_calls,
                        "tools_called": list(tools_called or ()),
                        "guard_passed": guard_passed,
                        "guard_retries": guard_retries,
                        "disambiguated": disambiguated,
                        "blocked_calls": blocked_calls,
                        "latency_ms": latency_ms,
                        "usage": usage or {},
                    },
                },
            },
            daemon=True,
        )
        thread.start()
