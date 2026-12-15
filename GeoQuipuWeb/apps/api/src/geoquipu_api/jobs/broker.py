"""Configuración del broker Dramatiq (Valkey en producción, StubBroker en pruebas)."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

import dramatiq
import redis
from dramatiq.brokers.redis import RedisBroker
from dramatiq.brokers.stub import StubBroker

from geoquipu_api.settings import get_api_settings
from geoquipu_api.telemetry import get_logger
from geoquipu_core import get_settings


def job_storage_key(job_id: str) -> str:
    """Clave estándar en Valkey/memoria para el estado de un job."""
    return f"geoquipu:job:{job_id}"


@lru_cache(maxsize=1)
def get_broker() -> dramatiq.Broker:
    """Inicializa y registra el broker Dramatiq según disponibilidad de Valkey."""
    settings = get_settings()
    api_settings = get_api_settings()
    broker: dramatiq.Broker

    if api_settings.api_enable_valkey:
        try:
            probe = redis.Redis.from_url(settings.valkey_url, socket_connect_timeout=0.5)
            probe.ping()
            probe.close()
            broker = RedisBroker(url=settings.valkey_url)
        except Exception as exc:
            get_logger().warning("dramatiq_valkey_unavailable_using_stub", error=str(exc))
            broker = StubBroker()
            broker.emit_after("process_boot")
    else:
        broker = StubBroker()
        broker.emit_after("process_boot")

    dramatiq.set_broker(broker)
    return broker


def build_job_state_backend() -> Any:
    """Crea un backend de estado para los actores Dramatiq que corren fuera de FastAPI."""
    from geoquipu_api.deps import build_state_backend

    return build_state_backend(get_settings(), get_api_settings())
