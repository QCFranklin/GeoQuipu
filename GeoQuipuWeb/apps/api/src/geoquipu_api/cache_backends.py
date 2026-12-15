"""Backends de estado (Valkey/memoria), caché de pesos `.gal` y caché L1 LRU [RNF-02]."""

from __future__ import annotations

import json
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Protocol
from uuid import uuid4

import redis
from libpysal.weights import W

from geoquipu_api.settings import ApiSettings
from geoquipu_api.telemetry import get_logger
from geoquipu_core import GeoLevel, Settings
from geoquipu_stats_spatial import parse_gal_text


class StateBackend(Protocol):
    """Abstracción común de caché, rate limit y almacenamiento de jobs (Valkey o memoria)."""

    def get_json(self, key: str) -> dict[str, Any] | None: ...

    def set_json(self, key: str, value: dict[str, Any], *, ttl_seconds: int = 3600) -> None: ...

    def check_rate_limit(self, bucket: str, *, limit: int, window_seconds: int) -> bool: ...

    def close(self) -> None: ...


class InMemoryStateBackend:
    """Implementación en memoria segura para entornos de prueba sin Valkey."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._kv: dict[str, tuple[float, str]] = {}
        self._rate: dict[str, list[float]] = {}

    def get_json(self, key: str) -> dict[str, Any] | None:
        now = time.monotonic()
        with self._lock:
            entry = self._kv.get(key)
            if entry is None:
                return None
            exp, payload = entry
            if exp < now:
                del self._kv[key]
                return None
            parsed = json.loads(payload)
            return parsed if isinstance(parsed, dict) else None

    def set_json(self, key: str, value: dict[str, Any], *, ttl_seconds: int = 3600) -> None:
        exp = time.monotonic() + ttl_seconds
        payload = json.dumps(value, ensure_ascii=False, default=str)
        with self._lock:
            self._kv[key] = (exp, payload)

    def check_rate_limit(self, bucket: str, *, limit: int, window_seconds: int) -> bool:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            timestamps = [t for t in self._rate.get(bucket, []) if t > cutoff]
            if len(timestamps) >= limit:
                self._rate[bucket] = timestamps
                return False
            timestamps.append(now)
            self._rate[bucket] = timestamps
            return True

    def close(self) -> None:
        return None


class ValkeyStateBackend:
    """Backend productivo sobre Valkey (Redis-compatible) para caché, jobs y rate limit."""

    def __init__(self, client: redis.Redis) -> None:
        self._client = client

    def get_json(self, key: str) -> dict[str, Any] | None:
        raw = self._client.get(key)
        if not raw:
            return None
        parsed = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else str(raw))
        return parsed if isinstance(parsed, dict) else None

    def set_json(self, key: str, value: dict[str, Any], *, ttl_seconds: int = 3600) -> None:
        payload = json.dumps(value, ensure_ascii=False, default=str)
        self._client.set(key, payload, ex=ttl_seconds)

    def check_rate_limit(self, bucket: str, *, limit: int, window_seconds: int) -> bool:
        now = time.time()
        cutoff = now - window_seconds
        member = f"{now:.6f}:{uuid4().hex[:8]}"
        pipe = self._client.pipeline()
        pipe.zremrangebyscore(bucket, 0, cutoff)
        pipe.zcard(bucket)
        pipe.zadd(bucket, {member: now})
        pipe.expire(bucket, window_seconds + 5)
        results = pipe.execute()
        current_count = int(results[1])
        if current_count >= limit:
            self._client.zrem(bucket, member)
            return False
        return True

    def close(self) -> None:
        self._client.close()


class WeightsCache:
    """Carga bajo demanda y cachea matrices `.gal` oficiales del release activo."""

    def __init__(self, release_dir: Path) -> None:
        self._release_dir = release_dir
        self._lock = threading.Lock()
        self._cache: dict[tuple[str, str, str], W] = {}

    def get_weights(
        self,
        dataset_id: str,
        geo_level: GeoLevel | str,
        weights_type: str = "queen",
    ) -> W | None:
        level_str = geo_level.value if isinstance(geo_level, GeoLevel) else str(geo_level)
        key = (dataset_id, level_str, weights_type)
        with self._lock:
            if key in self._cache:
                return self._cache[key]

        candidates = [
            self._release_dir / dataset_id / "weights" / f"{level_str}_{weights_type}_knn1.gal",
            self._release_dir / dataset_id / "weights" / f"{level_str}_{weights_type}.gal",
        ]
        for path in candidates:
            if path.is_file():
                w = parse_gal_text(path.read_text(encoding="utf-8"))
                with self._lock:
                    self._cache[key] = w
                return w
        return None


class HotResponseCache:
    """Caché L1 acotada en memoria para evitar re-serialización bajo alta concurrencia [RNF-02]."""

    def __init__(self, *, max_entries: int = 128) -> None:
        self._max_entries = max(1, max_entries)
        self._lock = threading.Lock()
        self._entries: OrderedDict[str, tuple[float, Any]] = OrderedDict()

    def get(self, key: str) -> Any | None:
        """Devuelve un artefacto vigente por clave o `None` si expiró o no existe."""
        now = time.monotonic()
        with self._lock:
            item = self._entries.get(key)
            if item is None:
                return None
            exp, value = item
            if exp < now:
                del self._entries[key]
                return None
            self._entries.move_to_end(key)
            return value

    def set(self, key: str, value: Any, *, ttl_seconds: int) -> None:
        """Almacena un artefacto con evicción LRU acotada y TTL máximo local de 300 s."""
        if ttl_seconds <= 0:
            return
        exp = time.monotonic() + min(ttl_seconds, 300)
        with self._lock:
            self._entries[key] = (exp, value)
            self._entries.move_to_end(key)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)

    def clear(self) -> None:
        """Vacía el caché L1 en memoria."""
        with self._lock:
            self._entries.clear()


def build_state_backend(settings: Settings, api_settings: ApiSettings) -> StateBackend:
    """Conecta con Valkey y cae limpiamente a backend en memoria si no está disponible."""
    if not api_settings.api_enable_valkey:
        return InMemoryStateBackend()
    try:
        client = redis.Redis.from_url(settings.valkey_url, socket_connect_timeout=0.5)
        client.ping()
        return ValkeyStateBackend(client)
    except Exception as exc:
        get_logger().warning("valkey_unavailable_using_memory", error=str(exc))
        return InMemoryStateBackend()
