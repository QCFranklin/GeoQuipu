"""Routers REST de GeoQuipu (`/api/v1`)."""

from geoquipu_api.routers.assets import router as assets_router
from geoquipu_api.routers.catalog import router as catalog_router
from geoquipu_api.routers.decision import router as decision_router
from geoquipu_api.routers.health import router as health_router
from geoquipu_api.routers.jobs import router as jobs_router
from geoquipu_api.routers.query import router as query_router
from geoquipu_api.routers.stats import router as stats_router
from geoquipu_api.routers.territory import router as territory_router

__all__ = [
    "assets_router",
    "catalog_router",
    "decision_router",
    "health_router",
    "jobs_router",
    "query_router",
    "stats_router",
    "territory_router",
]
