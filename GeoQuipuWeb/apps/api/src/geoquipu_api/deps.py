"""Contenedor de dependencias FastAPI y fachada de compatibilidad."""

from __future__ import annotations

import contextlib
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import polars as pl
from fastapi import Request

from geoquipu_api.cache_backends import (
    HotResponseCache,
    InMemoryStateBackend,
    StateBackend,
    ValkeyStateBackend,
    WeightsCache,
    build_state_backend,
)
from geoquipu_api.clickhouse_pool import (
    PooledClickHouseClient,
    build_clickhouse_client,
    verify_release_manifest_compatibility,
)
from geoquipu_api.settings import API_VERSION, ApiSettings, get_api_settings
from geoquipu_api.telemetry import get_logger
from geoquipu_api.territory_index import (
    TerritoryEntry,
    TerritoryIndex,
    TerritoryMatch,
    normalize_search_text,
)
from geoquipu_core import Settings, get_settings
from geoquipu_semantic import SemanticCatalog, load_catalog


@dataclass(slots=True)
class AppContainer:
    """Contenedor de dependencias de larga vida de la aplicación FastAPI."""

    settings: Settings
    api_settings: ApiSettings
    catalog: SemanticCatalog
    territory_index: TerritoryIndex
    weights_cache: WeightsCache
    state_backend: StateBackend
    clickhouse_client: Any | None
    process_pool: ProcessPoolExecutor
    release_dir: Path
    crosswalk_cache: pl.DataFrame | None = field(default=None)
    hot_cache: HotResponseCache = field(default_factory=HotResponseCache)

    def load_crosswalk(self) -> pl.DataFrame | None:
        """Obtiene `ubigeo_crosswalk` desde ClickHouse o desde el archivo Parquet del release."""
        if self.crosswalk_cache is not None:
            return self.crosswalk_cache
        if self.clickhouse_client is not None:
            try:
                res = self.clickhouse_client.query(
                    "SELECT crosswalk_id, source_dataset_id, source_geo_id, "
                    "target_dataset_id, target_geo_id, harmonized_geo_id, "
                    "peso_area, peso_poblacional, tipo_cambio, norma_legal, revisado_por "
                    "FROM ubigeo_crosswalk"
                )
                cols = list(res.column_names)
                rows = [dict(zip(cols, row, strict=True)) for row in res.result_rows]
                if rows:
                    self.crosswalk_cache = pl.DataFrame(rows)
                    return self.crosswalk_cache
            except Exception as exc:  # pragma: no cover - fallback a parquet
                get_logger().warning("crosswalk_clickhouse_fallback", error=str(exc))

        cw_path = self.release_dir / "harmonization" / "ubigeo_crosswalk.parquet"
        if cw_path.is_file():
            self.crosswalk_cache = pl.read_parquet(cw_path)
            return self.crosswalk_cache
        return None

    def close(self) -> None:
        self.process_pool.shutdown(wait=False, cancel_futures=True)
        self.state_backend.close()
        if self.clickhouse_client is not None and hasattr(self.clickhouse_client, "close"):
            with contextlib.suppress(Exception):
                self.clickhouse_client.close()


def create_app_container(
    *,
    settings: Settings | None = None,
    api_settings: ApiSettings | None = None,
    catalog: SemanticCatalog | None = None,
    clickhouse_client: Any | None = None,
    state_backend: StateBackend | None = None,
) -> AppContainer:
    """Construye el contenedor completo de dependencias para `create_app()`."""
    resolved_settings = settings or get_settings()
    resolved_api = api_settings or get_api_settings()
    release_dir = resolved_settings.release_dir
    verify_release_manifest_compatibility(release_dir, api_version=API_VERSION)
    resolved_catalog = catalog or load_catalog()
    territory_index = TerritoryIndex.from_release_dir(release_dir)
    weights_cache = WeightsCache(release_dir)
    resolved_state = state_backend or build_state_backend(resolved_settings, resolved_api)
    resolved_ch = (
        clickhouse_client
        if clickhouse_client is not None
        else build_clickhouse_client(resolved_settings, resolved_api)
    )
    pool = ProcessPoolExecutor(max_workers=resolved_api.api_process_pool_workers)
    return AppContainer(
        settings=resolved_settings,
        api_settings=resolved_api,
        catalog=resolved_catalog,
        territory_index=territory_index,
        weights_cache=weights_cache,
        state_backend=resolved_state,
        clickhouse_client=resolved_ch,
        process_pool=pool,
        release_dir=release_dir,
    )


def get_container(request: Request) -> AppContainer:
    """Obtiene el `AppContainer` desde `app.state` (con respaldo perezoso si no corrió lifespan)."""
    container = getattr(request.app.state, "container", None)
    if container is None:
        container = create_app_container()
        request.app.state.container = container
    return container


__all__ = [
    "AppContainer",
    "HotResponseCache",
    "InMemoryStateBackend",
    "PooledClickHouseClient",
    "StateBackend",
    "TerritoryEntry",
    "TerritoryIndex",
    "TerritoryMatch",
    "ValkeyStateBackend",
    "WeightsCache",
    "build_clickhouse_client",
    "build_state_backend",
    "create_app_container",
    "get_container",
    "normalize_search_text",
    "verify_release_manifest_compatibility",
]
