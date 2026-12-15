"""Pool ClickHouse de solo lectura y verificación semver de `manifest.json` [RNF-04, OPS-01]."""

from __future__ import annotations

import contextlib
import json
import queue
import re
from pathlib import Path
from typing import Any

import clickhouse_connect

from geoquipu_api.settings import API_VERSION, ApiSettings
from geoquipu_api.telemetry import get_logger
from geoquipu_core import AnalysisPreconditionFailedError, Settings


class PooledClickHouseClient:
    """Pool thread-safe de clientes `clickhouse-connect` para concurrencia ASGI [RNF-04]."""

    def __init__(
        self,
        *,
        host: str,
        port: int,
        username: str,
        password: str,
        database: str,
        max_pool_size: int = 24,
    ) -> None:
        self._conn_kwargs: dict[str, Any] = {
            "host": host,
            "port": port,
            "username": username,
            "password": password,
            "database": database,
            "connect_timeout": 2,
            "send_receive_timeout": 15,
        }
        self._pool: queue.LifoQueue[Any] = queue.LifoQueue(maxsize=max_pool_size)

    def _borrow(self) -> Any:
        try:
            return self._pool.get_nowait()
        except queue.Empty:
            return clickhouse_connect.get_client(**self._conn_kwargs)

    def _release(self, client: Any, *, broken: bool = False) -> None:
        if broken:
            with contextlib.suppress(Exception):
                client.close()
            return
        try:
            self._pool.put_nowait(client)
        except queue.Full:
            with contextlib.suppress(Exception):
                client.close()

    def query(self, query: str, parameters: dict[str, Any] | None = None, **kwargs: Any) -> Any:
        client = self._borrow()
        broken = False
        try:
            return client.query(query, parameters=parameters, **kwargs)
        except Exception:
            broken = True
            raise
        finally:
            self._release(client, broken=broken)

    def close(self) -> None:
        while True:
            try:
                client = self._pool.get_nowait()
            except queue.Empty:
                break
            with contextlib.suppress(Exception):
                client.close()


def build_clickhouse_client(settings: Settings, api_settings: ApiSettings) -> Any | None:
    """Crea el pool thread-safe de `clickhouse-connect` en modo solo lectura."""
    if not api_settings.api_enable_clickhouse:
        return None
    try:
        password = settings.clickhouse_password or "change_me_ro"
        client = PooledClickHouseClient(
            host=settings.clickhouse_host,
            port=settings.clickhouse_port,
            username=settings.clickhouse_user,
            password=password,
            database=settings.clickhouse_database,
        )
        client.query("SELECT 1")
        return client
    except Exception as exc:
        get_logger().warning("clickhouse_unavailable", error=str(exc))
        return None


_SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)")


def _parse_semver(version: str) -> tuple[int, int, int] | None:
    match = _SEMVER_RE.match(version.strip())
    if not match:
        return None
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def verify_release_manifest_compatibility(
    release_dir: Path,
    *,
    api_version: str = API_VERSION,
) -> dict[str, Any] | None:
    """Valida compatibilidad `min_api_version` de `manifest.json` al iniciar la API [OPS-01]."""
    manifest_path = release_dir / "manifest.json"
    if not manifest_path.is_file():
        return None
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise AnalysisPreconditionFailedError(
            f"No se pudo leer el manifiesto del release en `{manifest_path}`: {exc}"
        ) from exc
    if not isinstance(manifest, dict):
        return None
    min_api = manifest.get("min_api_version")
    if isinstance(min_api, str) and min_api.strip():
        parsed_min = _parse_semver(min_api)
        parsed_api = _parse_semver(api_version)
        if parsed_min is None:
            raise AnalysisPreconditionFailedError(
                f"`min_api_version` inválido en `manifest.json`: `{min_api}`."
            )
        if parsed_api is None or parsed_api < parsed_min:
            raise AnalysisPreconditionFailedError(
                f"El release `{manifest.get('release_id', release_dir.name)}` requiere "
                f"geoquipu-api >= {min_api}, pero la instancia actual ejecuta {api_version}."
            )
    return manifest
