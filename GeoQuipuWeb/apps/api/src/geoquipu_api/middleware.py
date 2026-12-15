"""Middlewares ASGI: límite de cuerpo, rate limit, cabeceras, OTel y CORS [RNF-07, OPS-02]."""

from __future__ import annotations

import re
import time

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from geoquipu_api.settings import ApiSettings
from geoquipu_api.telemetry import get_tracer, record_http_request
from geoquipu_core import AnalysisTooLargeError, RateLimitedError

_STATIC_SECURITY_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"strict-origin-when-cross-origin"),
    (b"x-frame-options", b"DENY"),
    (b"permissions-policy", b"geolocation=(), microphone=(), camera=()"),
)
_CHAT_DAILY_WINDOW_SECONDS = 86_400
_RATE_EXEMPT_PATHS = frozenset({"/health", "/api/v1/health", "/metrics", "/api/v1/metrics"})
_NUMERIC_OR_GEO_ID_SEGMENT_RE = re.compile(r"/([^/]+:[0-9a-zA-Z_-]+|\d{2,})(?=/|$)")


def _normalize_route_label(scope: Scope) -> str:
    raw_path = str(scope.get("path", "/"))
    route = scope.get("route")
    route_path = getattr(route, "path", None)
    if isinstance(route_path, str) and route_path:
        if raw_path.startswith("/api/v1/") and not route_path.startswith("/api/v1"):
            return f"/api/v1{route_path}"
        return route_path
    return _NUMERIC_OR_GEO_ID_SEGMENT_RE.sub("/{id}", raw_path)


class _PayloadTooLargeError(Exception):
    """Excepción interna al superar el tamaño máximo de cuerpo HTTP."""


class RequestSizeLimitMiddleware:
    """Middleware ASGI puro que limita el tamaño de cuerpo sin romper streaming."""

    def __init__(self, app: ASGIApp, *, max_bytes: int = 1_048_576) -> None:
        self.app = app
        self._max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = {k.lower(): v for k, v in scope.get("headers", [])}
        content_len_raw = headers.get(b"content-length")
        if content_len_raw is not None:
            try:
                if int(content_len_raw.decode("ascii")) > self._max_bytes:
                    await self._send_413(scope, send)
                    return
            except ValueError:
                pass

        received = 0
        response_started = False

        async def wrapped_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                body = message.get("body", b"")
                received += len(body)
                if received > self._max_bytes:
                    raise _PayloadTooLargeError()
            return message

        try:
            await self.app(scope, limited_receive, wrapped_send)
        except _PayloadTooLargeError:
            if not response_started:
                await self._send_413(scope, send)

    async def _send_413(self, scope: Scope, send: Send) -> None:
        err = AnalysisTooLargeError(
            f"La solicitud supera el límite máximo permitido ({self._max_bytes} bytes)."
        )
        problem = err.to_problem_detail(instance=str(scope.get("path", "/")))
        response = JSONResponse(
            status_code=problem.status,
            content=problem.model_dump(mode="json"),
            media_type="application/problem+json",
        )
        await response(scope, _empty_receive, send)


async def _empty_receive() -> Message:
    return {"type": "http.request", "body": b"", "more_body": False}


class ObservabilityAndSecurityMiddleware:
    """Middleware ASGI puro que agrega cabeceras defensivas, trazas OTel y métricas HTTP sin PII."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        t0 = time.perf_counter()
        method = str(scope.get("method", "GET")).upper()
        status_code = 500
        tracer = get_tracer("geoquipu.http")

        async def wrapped_send(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message.get("status", 200))
                headers = list(message.get("headers", []))
                existing = {k.lower() for k, _ in headers}
                for key, val in _STATIC_SECURITY_HEADERS:
                    if key not in existing:
                        headers.append((key, val))
                message = {**message, "headers": headers}
            await send(message)

        with tracer.start_as_current_span("http.server.request") as span:
            try:
                await self.app(scope, receive, wrapped_send)
            finally:
                duration_ms = (time.perf_counter() - t0) * 1000.0
                route_label = _normalize_route_label(scope)
                span.set_attribute("http.request.method", method)
                span.set_attribute("http.route", route_label)
                span.set_attribute("http.response.status_code", status_code)
                record_http_request(method, route_label, status_code, duration_ms)


class RateLimitMiddleware:
    """Middleware ASGI puro de ventana deslizante en Valkey (o memoria) sin afectar SSE [RNF-07]."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def _send_429(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
        *,
        path: str,
        message: str,
        retry_after: int,
    ) -> None:
        err = RateLimitedError(message)
        problem = err.to_problem_detail(instance=path)
        response = JSONResponse(
            status_code=problem.status,
            content=problem.model_dump(mode="json"),
            media_type="application/problem+json",
            headers={"Retry-After": str(retry_after)},
        )
        await response(scope, receive, send)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        app = scope.get("app")
        state = getattr(app, "state", None)
        container = getattr(state, "container", None)
        if container is None:
            await self.app(scope, receive, send)
            return

        api_cfg: ApiSettings = container.api_settings
        if not api_cfg.api_rate_limit_enabled:
            await self.app(scope, receive, send)
            return

        path = str(scope.get("path", "/"))
        method = str(scope.get("method", "GET")).upper()
        if method == "OPTIONS" or path in _RATE_EXEMPT_PATHS or path.startswith("/api/v1/assets/"):
            await self.app(scope, receive, send)
            return

        client = scope.get("client")
        client_ip = str(client[0]) if client and len(client) >= 1 else "unknown"

        if path == "/api/v1/chat/stream":
            minute_allowed = container.state_backend.check_rate_limit(
                f"geoquipu:ratelimit:chat:min:{client_ip}",
                limit=api_cfg.api_chat_rate_limit_requests,
                window_seconds=api_cfg.api_rate_limit_window_seconds,
            )
            if not minute_allowed:
                await self._send_429(
                    scope,
                    receive,
                    send,
                    path=path,
                    message=(
                        "Límite de consultas a QuipuBot por minuto excedido; "
                        "intente nuevamente luego."
                    ),
                    retry_after=api_cfg.api_rate_limit_window_seconds,
                )
                return

            daily_allowed = container.state_backend.check_rate_limit(
                f"geoquipu:ratelimit:chat:day:{client_ip}",
                limit=api_cfg.api_chat_daily_limit_requests,
                window_seconds=_CHAT_DAILY_WINDOW_SECONDS,
            )
            if not daily_allowed:
                await self._send_429(
                    scope,
                    receive,
                    send,
                    path=path,
                    message=(
                        "Cuota diaria de consultas a QuipuBot alcanzada; "
                        "intente nuevamente mañana."
                    ),
                    retry_after=_CHAT_DAILY_WINDOW_SECONDS,
                )
                return
            await self.app(scope, receive, send)
            return

        allowed = container.state_backend.check_rate_limit(
            f"geoquipu:ratelimit:{client_ip}",
            limit=api_cfg.api_rate_limit_requests,
            window_seconds=api_cfg.api_rate_limit_window_seconds,
        )
        if not allowed:
            await self._send_429(
                scope,
                receive,
                send,
                path=path,
                message="Demasiadas solicitudes en la ventana de tiempo; intente nuevamente luego.",
                retry_after=api_cfg.api_rate_limit_window_seconds,
            )
            return
        await self.app(scope, receive, send)


def register_middlewares(app: FastAPI, api_settings: ApiSettings) -> None:
    """Registra middlewares de tamaño, rate limiting, observabilidad, cabeceras y CORS."""
    app.add_middleware(RateLimitMiddleware)
    app.add_middleware(RequestSizeLimitMiddleware, max_bytes=api_settings.api_max_request_bytes)
    app.add_middleware(ObservabilityAndSecurityMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=api_settings.api_cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[
            "X-GeoQuipu-Format",
            "Accept-Ranges",
            "Content-Range",
            "Content-Length",
            "ETag",
        ],
    )
