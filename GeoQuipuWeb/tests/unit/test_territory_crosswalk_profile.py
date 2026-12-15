"""Pruebas de equivalencia UBIGEO (Lima 15 ↔ 26/27 y `harm:`) en ficha territorial."""

from __future__ import annotations

from pathlib import Path

from geoquipu_api.deps import create_app_container
from geoquipu_api.services.contracts import IndicatorQueryRequest
from geoquipu_api.services.indicator_service import (
    query_indicator_http_payload,
    try_get_cached_indicator_http_payload,
)
from geoquipu_api.services.territory_service import get_territory_profile
from geoquipu_core import GeoLevel, Settings


def test_territory_profile_resolves_lima_crosswalk_and_harm_ids() -> None:
    release_dir = Path("data/release/dr-dev-r0")
    assert (release_dir / "censo_2025" / "dict" / "diccionario_geografico.parquet").is_file()
    container = create_app_container(
        settings=Settings(geoquipu_data_release="dr-dev-r0"),
        clickhouse_client=None,
    )
    container.clickhouse_client = None
    try:
        # Miraflores 2017 solicitado contra Censo 2025 -> resuelve dist:270122 sin 422
        p_25 = get_territory_profile(container, geo_id="dist:150122", dataset_id="censo_2025")
        assert p_25.territory.geo_id == "dist:270122"

        # Miraflores 2025 solicitado contra Censo 2017 -> resuelve dist:150122 sin 422
        p_17 = get_territory_profile(container, geo_id="dist:270122", dataset_id="censo_2017")
        assert p_17.territory.geo_id == "dist:150122"

        # ID armonizado harm:2017_2025:150122 -> resuelve en ambos censos
        p_harm = get_territory_profile(
            container,
            geo_id="harm:2017_2025:150122",
            dataset_id="censo_2025",
        )
        assert p_harm.territory.geo_id == "dist:270122"

        # Provincia y departamento de Lima
        p_prov = get_territory_profile(container, geo_id="prov:1501", dataset_id="censo_2025")
        assert p_prov.territory.geo_id == "prov:2701"

        p_dpto = get_territory_profile(container, geo_id="dpto:15", dataset_id="censo_2025")
        assert p_dpto.territory.geo_id in {"dpto:27", "dpto:26"}

        # Series oficiales agg_* via query_indicator_http_payload + pre-cache check sin 404
        req = IndicatorQueryRequest(
            dataset_id="censo_2025",
            metric_id="agg_pob_censada",
            geo_level=GeoLevel.PROVINCIA,
            parent_geo_id="dpto:08",
        )
        assert try_get_cached_indicator_http_payload(container, req, accept_json=False) is None
        payload_bytes, media_type = query_indicator_http_payload(
            container, req, accept_json=True
        )
        assert media_type == "application/json"
        assert b"prov:0813" in payload_bytes
    finally:
        container.close()
