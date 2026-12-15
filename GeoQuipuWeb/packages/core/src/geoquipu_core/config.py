"""Configuración tipada por variables de entorno para GeoQuipu."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_ENV_FILE = Path(__file__).resolve().parents[4] / "apps" / "api" / ".env"


class Settings(BaseSettings):
    """Configuración global de la plataforma GeoQuipu."""

    model_config = SettingsConfigDict(
        env_file=(".env", str(_BACKEND_ENV_FILE)),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    geoquipu_data_dir: Path = Path("data")
    geoquipu_data_release: str = "dr-dev-r0"
    geoquipu_min_cell: int = Field(default=10, ge=1)
    geoquipu_tiles_base_url: str = "http://localhost:8080/tiles"

    clickhouse_host: str = "127.0.0.1"
    clickhouse_port: int = Field(default=8123, ge=1, le=65535)
    clickhouse_user: str = "geoquipu_ro"
    clickhouse_password: str = ""

    valkey_url: str = "redis://127.0.0.1:6379/0"

    quipubot_model_fast: str = ""
    quipubot_model_main: str = ""
    quipubot_model_fallback: str = ""
    quipubot_sql_fallback: bool = False

    otel_exporter_otlp_endpoint: str = ""

    @property
    def release_slug(self) -> str:
        """Slug seguro para identificar el release en esquemas SQL."""
        slug = re.sub(r"[^a-zA-Z0-9]+", "_", self.geoquipu_data_release).strip("_").lower()
        return slug or "dev"

    @property
    def clickhouse_database(self) -> str:
        """Nombre de la base de datos ClickHouse asociada al release activo."""
        return f"geoquipu_{self.release_slug}"

    @property
    def release_dir(self) -> Path:
        """Directorio inmutable del release activo."""
        return self.geoquipu_data_dir / "release" / self.geoquipu_data_release


@lru_cache
def get_settings() -> Settings:
    """Devuelve la instancia cacheada de configuración global."""
    return Settings()
