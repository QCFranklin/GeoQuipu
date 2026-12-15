"""Aplicación FastAPI raíz de GeoQuipu: REST `/api/v1`, QuipuBot SSE y MCP [SPEC-03, ARCH-04]."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from mcp.server.transport_security import TransportSecuritySettings

from geoquipu_api.deps import AppContainer, create_app_container
from geoquipu_api.mcp_server import create_mcp_server
from geoquipu_api.middleware import register_middlewares
from geoquipu_api.routers import (
    assets_router,
    catalog_router,
    decision_router,
    health_router,
    jobs_router,
    query_router,
    stats_router,
    territory_router,
)
from geoquipu_api.routers.chat import router as chat_router
from geoquipu_api.settings import API_VERSION, ApiSettings, get_api_settings
from geoquipu_api.telemetry import configure_telemetry, render_prometheus_metrics
from geoquipu_core import GeoQuipuError, ProblemDetail, get_settings

_PROVIDER_ENV_KEYS = (
    "GOOGLE_API_KEY",
    "GEMINI_API_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "OPENROUTER_API_KEY",
    "DEEPSEEK_API_KEY",
    "MISTRAL_API_KEY",
    "GROQ_API_KEY",
    "XAI_API_KEY",
    "COHERE_API_KEY",
    "FIREWORKS_API_KEY",
    "TOGETHER_API_KEY",
    "CEREBRAS_API_KEY",
    "HUGGINGFACE_API_KEY",
    "QUIPUBOT_FALLBACK_API_KEY",
)


def _hydrate_provider_env_from_dotenv() -> None:
    """Carga claves LLM locales exclusivamente en el backend desde `apps/api/.env`."""
    if "PYTEST_CURRENT_TEST" in os.environ:
        return
    candidates = [
        Path("apps/api/.env"),
        Path(__file__).resolve().parents[2] / ".env",
        Path(".env"),
    ]
    dotenv_path = next((p for p in candidates if p.is_file()), None)
    if dotenv_path is None:
        return
    for raw_line in dotenv_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        if key not in _PROVIDER_ENV_KEYS:
            continue
        cleaned = val.strip().strip('"').strip("'")
        if cleaned:
            os.environ.setdefault(key, cleaned)


def create_app(
    *,
    container: AppContainer | None = None,
    api_settings: ApiSettings | None = None,
    quipubot_model: object | None = None,
) -> FastAPI:
    """Construye la aplicación FastAPI completa con routers REST, QuipuBot SSE y MCP."""
    resolved_api = api_settings or (container.api_settings if container else get_api_settings())
    core_settings = container.settings if container else get_settings()
    configure_telemetry(core_settings.otel_exporter_otlp_endpoint)

    mcp_ref: list[AppContainer | None] = [container]

    def _get_mcp_container() -> AppContainer:
        if mcp_ref[0] is None:
            mcp_ref[0] = create_app_container(api_settings=resolved_api)
        return mcp_ref[0]

    mcp_server = create_mcp_server(_get_mcp_container)
    mcp_asgi = mcp_server.streamable_http_app(
        streamable_http_path="/mcp",
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI) -> AsyncIterator[None]:
        _hydrate_provider_env_from_dotenv()
        owns_container = (
            container is None and getattr(app_instance.state, "container", None) is None
        )
        active = getattr(app_instance.state, "container", None)
        if active is None:
            active = container or create_app_container(api_settings=resolved_api)
            app_instance.state.container = active
        mcp_ref[0] = active
        async with mcp_server.session_manager.run():
            try:
                yield
            finally:
                if owns_container and getattr(app_instance.state, "container", None) is not None:
                    app_instance.state.container.close()

    app = FastAPI(
        title="GeoQuipu API",
        version=API_VERSION,
        description=(
            "API analítica, geoestadística y conversacional sobre datos oficiales del INEI."
        ),
        openapi_url="/api/v1/openapi.json",
        docs_url="/api/v1/docs",
        redoc_url="/api/v1/redoc",
        lifespan=lifespan,
    )
    if container is not None:
        app.state.container = container
        mcp_ref[0] = container
    if quipubot_model is not None:
        app.state.quipubot_model_override = quipubot_model

    register_middlewares(app, resolved_api)

    @app.exception_handler(GeoQuipuError)
    async def handle_domain_error(request: Request, exc: GeoQuipuError) -> JSONResponse:
        problem = exc.to_problem_detail(instance=str(request.url.path))
        return JSONResponse(
            status_code=problem.status,
            content=problem.model_dump(mode="json"),
            media_type="application/problem+json",
        )

    @app.get("/health", tags=["Salud"])
    async def legacy_health() -> dict[str, str]:
        """Endpoint liviano de liveness para sondas y retrocompatibilidad."""
        return {
            "status": "ok",
            "release": core_settings.geoquipu_data_release,
        }

    @app.get("/metrics", include_in_schema=False)
    async def root_prometheus_metrics() -> PlainTextResponse:
        """Expone métricas Prometheus en `/metrics` para scraping de infraestructura [OPS-02]."""
        return PlainTextResponse(
            render_prometheus_metrics(),
            media_type="text/plain; version=0.0.4; charset=utf-8",
        )

    api_v1 = APIRouter(
        prefix="/api/v1",
        responses={
            404: {"model": ProblemDetail},
            409: {"model": ProblemDetail},
            413: {"model": ProblemDetail},
            422: {"model": ProblemDetail},
            429: {"model": ProblemDetail},
        },
    )
    api_v1.include_router(assets_router)
    api_v1.include_router(health_router)
    api_v1.include_router(catalog_router)
    api_v1.include_router(decision_router)
    api_v1.include_router(territory_router)
    api_v1.include_router(query_router)
    api_v1.include_router(stats_router)
    api_v1.include_router(jobs_router)
    api_v1.include_router(chat_router)
    app.include_router(api_v1)

    # Registra únicamente la ruta `/mcp` (Streamable HTTP) sin capturar el resto de rutas `/`
    app.router.routes.extend(mcp_asgi.routes)
    return app


app = create_app()
