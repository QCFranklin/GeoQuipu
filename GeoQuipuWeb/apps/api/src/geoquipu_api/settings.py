"""Configuración específica de la API FastAPI, CORS, caché y QuipuBot [ARCH-04]."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from geoquipu_core import Settings, get_settings

_BACKEND_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"
API_VERSION = "0.1.0"


class ApiSettings(BaseSettings):
    """Parámetros operativos de la capa HTTP, Valkey, MCP y QuipuBot."""

    model_config = SettingsConfigDict(
        env_file=(".env", str(_BACKEND_ENV_FILE)),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    api_cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:4173",
            "http://127.0.0.1:4173",
        ]
    )
    api_max_request_bytes: int = Field(default=1_048_576, ge=1024)
    api_rate_limit_enabled: bool = True
    api_rate_limit_requests: int = Field(default=60, ge=1)
    api_chat_rate_limit_requests: int = Field(default=10, ge=1)
    api_chat_daily_limit_requests: int = Field(default=100, ge=1)
    api_rate_limit_window_seconds: int = Field(default=60, ge=1)
    api_cache_ttl_seconds: int = Field(default=3600, ge=10)
    api_process_pool_workers: int = Field(
        default_factory=lambda: max(1, min(4, (os.cpu_count() or 2) - 1)),
        ge=1,
        le=16,
    )
    api_enable_valkey: bool = True
    api_enable_clickhouse: bool = True

    quipubot_max_tool_calls: int = Field(default=15, ge=1, le=30)
    quipubot_max_history_messages: int = Field(default=20, ge=1, le=100)
    quipubot_max_history_tokens: int = Field(default=16_000, ge=512, le=128_000)
    quipubot_fallback_api_key: str = ""

    langfuse_host: str = ""
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""

    @property
    def core(self) -> Settings:
        """Retorna la configuración base compartida de `geoquipu_core`."""
        return get_settings()


@lru_cache
def get_api_settings() -> ApiSettings:
    """Devuelve la instancia cacheada de configuración API."""
    return ApiSettings()
