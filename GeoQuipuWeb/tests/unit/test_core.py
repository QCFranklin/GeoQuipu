"""Pruebas unitarias de `packages/core` y contratos iniciales (`IMPL-01 §2.1`, `VER-01`)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from geoquipu_api.main import create_app
from geoquipu_core import (
    AnalysisContext,
    AnalysisProvenance,
    ComparabilityLevel,
    DatasetNotFoundError,
    ErrorCode,
    GeoLevel,
    HarmonizationMode,
    HarmonizationProvenance,
    OperationCostEstimate,
    OperationResult,
    OperationSummary,
    QualityFlag,
    Settings,
    TerritoryAmbiguousError,
    build_analysis_cache_key,
    evaluate_cell_quality,
    extract_ubigeo,
    format_geo_id,
    normalize_ubigeo,
    parent_geo_id,
    parse_geo_id,
)


def test_ubigeo_preserves_leading_zeros_and_rejects_int() -> None:
    """Invariante D-01: UBIGEO siempre textual, preservando ceros a la izquierda."""
    assert normalize_ubigeo("010101") == "010101"
    assert normalize_ubigeo("01", level="departamento") == "01"
    assert normalize_ubigeo("0101", level="provincia") == "0101"
    assert normalize_ubigeo("0101010001", level="centro_poblado") == "0101010001"

    with pytest.raises(TypeError):
        normalize_ubigeo(10101)  # type: ignore[arg-type]

    with pytest.raises(ValueError):
        normalize_ubigeo("10101")


@given(
    ccdd=st.integers(min_value=1, max_value=25),
    prov=st.integers(min_value=1, max_value=20),
    dist=st.integers(min_value=1, max_value=99),
)
def test_property_geo_id_roundtrip_distrito(ccdd: int, prov: int, dist: int) -> None:
    """Property check: formatear y parsear distritos preserva el UBIGEO exacto de 6 dígitos."""
    ubigeo = f"{ccdd:02d}{prov:02d}{dist:02d}"
    geo_id = format_geo_id(GeoLevel.DISTRITO, ubigeo)
    parsed = parse_geo_id(geo_id)
    assert parsed.geo_level == GeoLevel.DISTRITO
    assert parsed.ubigeo == ubigeo
    assert parsed.ccdd == f"{ccdd:02d}"
    assert parsed.provincia == f"{ccdd:02d}{prov:02d}"
    assert extract_ubigeo(geo_id) == ubigeo
    assert parent_geo_id(geo_id) == f"prov:{ccdd:02d}{prov:02d}"


def test_geo_id_hierarchy_and_special_levels() -> None:
    assert parent_geo_id("mzn:18010100601001A") == "zona:18010100601"
    assert parent_geo_id("zona:18010100601") == "dist:180101"
    assert parent_geo_id("ccpp:1801010001") == "dist:180101"
    assert parent_geo_id("dist:180101") == "prov:1801"
    assert parent_geo_id("prov:1801") == "dpto:18"
    assert parent_geo_id("dpto:18") == "pais:PER"
    assert parent_geo_id("pais:PER") is None

    harm = parse_geo_id("harm:2017_2025:150101")
    assert harm.geo_level == GeoLevel.ARMONIZADA
    assert harm.crosswalk_id == "2017_2025"
    assert harm.ubigeo == "150101"

    h3 = parse_geo_id("h3:888e62a405fffff")
    assert h3.geo_level == GeoLevel.H3_R8


def test_provenance_and_quality_flags() -> None:
    prov = AnalysisProvenance(
        release_id="dr-2026.12-r1",
        catalog_version="1.0.0",
        dataset_id="censo_2017",
        comparison_dataset_id="censo_2025",
        metric_id="agua_red_publica_viv",
        metric_version=1,
        geo_level="distrito",
        territory_scope="dpto:18",
        source_table="agregados_distrito",
        n_units=20,
        n_units_suppressed=0,
        n_observations_valid=48120,
        n_excluded_or_missing=12,
        harmonization=HarmonizationProvenance(
            crosswalk_id="2017_2025",
            mode=HarmonizationMode.FRONTERAS_CONSTANTES,
            comparability=ComparabilityLevel.EXACTA,
        ),
        statistical_methods=["wilson_ci"],
        random_seed=42,
        warnings=[],
        citation="INEI - Censo 2017 y Censo 2025",
        execution_ms=14,
    )
    assert prov.metric_id == "agua_red_publica_viv"

    with pytest.raises(ValidationError):
        AnalysisProvenance.model_validate({**prov.model_dump(), "campo_extra": True})

    suppressed, flags_small = evaluate_cell_quality(9, min_cell=10)
    assert suppressed is True
    assert flags_small == [QualityFlag.SUPPRESSED]

    suppressed_ok, flags_low = evaluate_cell_quality(25, min_cell=10, cv_pct=22.5)
    assert suppressed_ok is False
    assert flags_low == [QualityFlag.LOW_RELIABILITY, QualityFlag.CV_REFERENCIAL]

    _, flags_high_cv = evaluate_cell_quality(50, min_cell=10, cv_pct=35.0)
    assert flags_high_cv == [QualityFlag.CV_NO_CONFIABLE]


def test_errors_rfc9457_and_settings() -> None:
    exc = TerritoryAmbiguousError(
        "Se encontraron múltiples territorios con el nombre 'Santa Rosa'.",
        extensions={"candidates": [{"geo_id": "dist:150134", "nombre": "Santa Rosa"}]},
    )
    problem = exc.to_problem_detail(instance="/api/v1/territories/resolve")
    assert problem.status == 409
    assert problem.code == ErrorCode.TERRITORY_AMBIGUOUS
    assert problem.instance == "/api/v1/territories/resolve"
    assert problem.extensions["candidates"][0]["geo_id"] == "dist:150134"

    settings = Settings(geoquipu_data_release="dr-2026.12-r1")
    assert settings.clickhouse_database == "geoquipu_dr_2026_12_r1"


def test_api_health_and_rfc9457_handler() -> None:
    app = create_app()

    @app.get("/_test_missing")
    async def missing_route() -> None:
        raise DatasetNotFoundError("Dataset inexistente")

    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"

    err = client.get("/_test_missing")
    assert err.status_code == 404
    assert err.headers["content-type"].startswith("application/problem+json")
    assert err.json()["code"] == "DATASET_NOT_FOUND"


def test_analysis_contracts_and_cache_key_determinism() -> None:
    ctx = AnalysisContext(release_id="dr-dev-r0", dataset_id="censo_2017", metric_id="tasa_agua")
    assert ctx.min_cell == 10
    assert ctx.random_seed == 42

    k1 = build_analysis_cache_key(
        release_id=ctx.release_id,
        operation="wilson_ci",
        params={"confidence": 0.95, "per": 100.0},
        dataset_id=ctx.dataset_id,
        geo_level="distrito",
        territory_scope="dpto:08",
        metric_id=ctx.metric_id,
    )
    k2 = build_analysis_cache_key(
        release_id=ctx.release_id,
        operation="wilson_ci",
        params={"per": 100.0, "confidence": 0.95},
        dataset_id=ctx.dataset_id,
        geo_level="distrito",
        territory_scope="dpto:08",
        metric_id=ctx.metric_id,
    )
    k3 = build_analysis_cache_key(
        release_id=ctx.release_id,
        operation="wilson_ci",
        params={"per": 1.0, "confidence": 0.95},
        dataset_id=ctx.dataset_id,
        geo_level="distrito",
        territory_scope="dpto:08",
        metric_id=ctx.metric_id,
    )
    assert len(k1) == 64
    assert k1 == k2
    assert k1 != k3

    cost = OperationCostEstimate(
        operation="moran_global",
        n_units=132,
        mode="sync",
        estimated_seconds=0.05,
        estimated_memory_mb=9.0,
        max_sync_units=5000,
        max_job_units=250000,
    )
    summary = OperationSummary(operation="wilson_ci", n_units=1, n_valid=1)
    prov = AnalysisProvenance(
        release_id="dr-dev-r0",
        catalog_version="0.1.0",
        dataset_id="censo_2017",
        metric_id="tasa_agua",
        metric_version=1,
        geo_level="distrito",
        territory_scope="dpto:08",
        source_table="agregados_distrito",
        n_units=1,
        n_units_suppressed=0,
        n_observations_valid=100,
        n_excluded_or_missing=0,
        statistical_methods=["wilson_ci"],
        random_seed=42,
        warnings=[],
        citation="INEI",
        execution_ms=1,
    )
    res = OperationResult[OperationSummary, dict[str, int]](
        values=[{"valor": 1}],
        summary=summary,
        provenance=prov,
        cache_key=k1,
        cost_estimate=cost,
    )
    assert res.cache_key == k1
    assert res.cost_estimate is not None
    assert res.cost_estimate.mode == "sync"
