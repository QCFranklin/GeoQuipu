"""Pruebas unitarias e invariantes de `geoquipu-harmonization` (`SPEC-02`, `VER-01 §3.1`)."""

from __future__ import annotations

import json
import math
from datetime import date
from pathlib import Path

import geopandas as gpd
import polars as pl
import pytest
from shapely.geometry import Polygon

from geoquipu_core import (
    AnalysisPreconditionFailedError,
    ComparabilityLevel,
    CrosswalkNotAvailableError,
    HarmonizationMode,
    MetricNotComparableError,
    QualityFlag,
)
from geoquipu_etl.geo.harmonization import build_harmonization_artifacts
from geoquipu_harmonization import (
    CROSSWALK_POLARS_SCHEMA,
    apply_crosswalk,
    build_crosswalk_table,
    compose_crosswalks,
    decimal_year,
    exact_years_between,
    normalize_lima_ubigeo,
    validate_crosswalk_invariants,
)


def _make_sample_units() -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    src_units = pl.DataFrame(
        {
            "geo_id": [
                "dist:010101",
                "dist:150101",
                "dist:150201",
                "dist:180101",
                "dist:040101",
                "dist:040102",
                "dist:030604",
                "dist:030611",
            ],
            "codigo": [
                "010101",
                "150101",
                "150201",
                "180101",
                "040101",
                "040102",
                "030604",
                "030611",
            ],
            "area_km2": [100.0, 22.0, 120.0, 400.0, 50.0, 60.0, 200.0, 150.0],
            "poblacion_referencia": [1000.0, 2000.0, 800.0, 3000.0, 500.0, 700.0, 1200.0, 900.0],
        }
    )
    tgt_units = pl.DataFrame(
        {
            "geo_id": [
                "dist:010101",
                "dist:270101",
                "dist:260201",
                "dist:180101",
                "dist:180107",
                "dist:040101",
                "dist:030604",
                "dist:030611",
                "dist:030612",
            ],
            "codigo": [
                "010101",
                "270101",
                "260201",
                "180101",
                "180107",
                "040101",
                "030604",
                "030611",
                "030612",
            ],
            "area_km2": [100.0, 22.0, 120.0, 280.0, 120.0, 110.0, 150.0, 120.0, 80.0],
            "poblacion_referencia": [
                1100.0,
                2100.0,
                820.0,
                2100.0,
                900.0,
                1250.0,
                950.0,
                750.0,
                400.0,
            ],
        }
    )
    overlaps = pl.DataFrame(
        {
            "source_geo_id": [
                "dist:010101",
                "dist:150101",
                "dist:150201",
                "dist:180101",
                "dist:180101",
                "dist:040101",
                "dist:040102",
                "dist:010101",  # sliver < 1% debe ignorarse
            ],
            "target_geo_id": [
                "dist:010101",
                "dist:270101",
                "dist:260201",
                "dist:180101",
                "dist:180107",
                "dist:040101",
                "dist:040101",
                "dist:270101",
            ],
            "area_interseccion": [100.0, 22.0, 120.0, 280.0, 120.0, 50.0, 60.0, 0.2],
            "peso_area_source": [1.0, 1.0, 1.0, 0.70, 0.30, 1.0, 1.0, 0.002],
        }
    )
    norms = pl.DataFrame(
        {
            "ubigeo_nuevo": ["180107", "030612", "030612"],
            "ubigeo_madre": ["180101", "030604", "030611"],
            "norma_legal": ["Ley N° 31216", "Ley N° 31186", "Ley N° 31186"],
        }
    )
    return src_units, tgt_units, overlaps, norms


def test_build_crosswalk_covers_recodification_split_fusion_and_invariants() -> None:
    """Verifica D-06, recodificación Lima 26/27<->15, escisión, fusión y multiorigen."""
    assert normalize_lima_ubigeo("270101") == "150101"
    assert normalize_lima_ubigeo("260201") == "150201"
    assert normalize_lima_ubigeo("010101") == "010101"

    src_units, tgt_units, overlaps, norms = _make_sample_units()
    cw = build_crosswalk_table(
        crosswalk_id="2017_2025",
        from_dataset_id="censo_2017",
        to_dataset_id="censo_2025",
        source_units=src_units,
        target_units=tgt_units,
        spatial_overlaps=overlaps,
        normative_splits=norms,
    )
    validate_crosswalk_invariants(cw)

    by_pair = {
        (r["source_geo_id"], r["target_geo_id"]): r for r in cw.iter_rows(named=True)
    }

    assert by_pair[("dist:010101", "dist:010101")]["tipo_cambio"] == "sin_cambio"
    assert by_pair[("dist:010101", "dist:010101")]["revisado_por"] == "automatico"
    # Sliver < 1% ignorado
    assert ("dist:010101", "dist:270101") not in by_pair

    # Lima 15 -> 26 / 27
    assert by_pair[("dist:150101", "dist:270101")]["tipo_cambio"] == "recodificacion"
    assert by_pair[("dist:150101", "dist:270101")]["harmonized_geo_id"] == "harm:2017_2025:150101"
    assert by_pair[("dist:150201", "dist:260201")]["tipo_cambio"] == "recodificacion"
    assert by_pair[("dist:150201", "dist:260201")]["harmonized_geo_id"] == "harm:2017_2025:150201"

    # Escisión 1 -> 2 (Moquegua -> Moquegua + San Antonio)
    assert by_pair[("dist:180101", "dist:180101")]["tipo_cambio"] == "escision"
    assert by_pair[("dist:180101", "dist:180107")]["tipo_cambio"] == "escision"
    assert by_pair[("dist:180101", "dist:180107")]["norma_legal"] == "Ley N° 31216"
    assert (
        by_pair[("dist:180101", "dist:180101")]["harmonized_geo_id"]
        == by_pair[("dist:180101", "dist:180107")]["harmonized_geo_id"]
        == "harm:2017_2025:180101"
    )
    assert by_pair[("dist:180101", "dist:180101")]["peso_poblacional"] == pytest.approx(
        0.7, abs=1e-9
    )
    assert by_pair[("dist:180101", "dist:180107")]["peso_poblacional"] == pytest.approx(
        0.3, abs=1e-9
    )

    # Fusión 2 -> 1
    assert by_pair[("dist:040101", "dist:040101")]["tipo_cambio"] == "fusion"
    assert by_pair[("dist:040102", "dist:040101")]["tipo_cambio"] == "fusion"
    assert (
        by_pair[("dist:040101", "dist:040101")]["harmonized_geo_id"]
        == by_pair[("dist:040102", "dist:040101")]["harmonized_geo_id"]
        == "harm:2017_2025:040101"
    )

    # Escisión multi-madre (Ahuayro desde Huaccana + Los Chankas -> 1 solo clúster conexo)
    assert (
        by_pair[("dist:030604", "dist:030612")]["harmonized_geo_id"]
        == by_pair[("dist:030611", "dist:030612")]["harmonized_geo_id"]
        == "harm:2017_2025:030604"
    )


def test_crosswalk_validation_errors_and_unmatched() -> None:
    """Valida fallos ruidosos cuando faltan correspondencias o se rompe Σ peso == 1."""
    src_units, tgt_units, overlaps, norms = _make_sample_units()

    with pytest.raises(ValueError, match="destino sin correspondencia"):
        build_crosswalk_table(
            crosswalk_id="2017_2025",
            from_dataset_id="censo_2017",
            to_dataset_id="censo_2025",
            source_units=src_units,
            target_units=tgt_units,
            spatial_overlaps=overlaps,
            normative_splits=None,
        )

    extra_src = pl.concat(
        [
            src_units,
            pl.DataFrame(
                {
                    "geo_id": ["dist:999999"],
                    "codigo": ["999999"],
                    "area_km2": [10.0],
                    "poblacion_referencia": [10.0],
                }
            ),
        ]
    )
    with pytest.raises(ValueError, match="origen sin correspondencia"):
        build_crosswalk_table(
            crosswalk_id="2017_2025",
            from_dataset_id="censo_2017",
            to_dataset_id="censo_2025",
            source_units=extra_src,
            target_units=tgt_units,
            spatial_overlaps=overlaps,
            normative_splits=norms,
        )

    with pytest.raises(ValueError, match="no puede estar vacío"):
        validate_crosswalk_invariants(pl.DataFrame(schema=CROSSWALK_POLARS_SCHEMA))

    valid_cw = build_crosswalk_table(
        crosswalk_id="2017_2025",
        from_dataset_id="censo_2017",
        to_dataset_id="censo_2025",
        source_units=src_units,
        target_units=tgt_units,
        spatial_overlaps=overlaps,
        normative_splits=norms,
    )
    dup_cw = pl.concat([valid_cw, valid_cw.head(1)])
    with pytest.raises(ValueError, match="Pares duplicados"):
        validate_crosswalk_invariants(dup_cw)

    bad_weights = valid_cw.with_columns(pl.lit(0.5).alias("peso_poblacional"))
    with pytest.raises(ValueError, match="D-06"):
        validate_crosswalk_invariants(bad_weights)


def test_compose_crosswalks_2007_to_2025() -> None:
    """Verifica composición transitiva `2007_2017` ∘ `2017_2025` → `2007_2025`."""
    src_a = pl.DataFrame(
        {
            "geo_id": ["dist:180101", "dist:150101"],
            "codigo": ["180101", "150101"],
            "area_km2": [400.0, 22.0],
            "poblacion_referencia": [2500.0, 1800.0],
        }
    )
    mid_b = pl.DataFrame(
        {
            "geo_id": ["dist:180101", "dist:150101"],
            "codigo": ["180101", "150101"],
            "area_km2": [400.0, 22.0],
            "poblacion_referencia": [3000.0, 2000.0],
        }
    )
    tgt_c = pl.DataFrame(
        {
            "geo_id": ["dist:180101", "dist:180107", "dist:270101"],
            "codigo": ["180101", "180107", "270101"],
            "area_km2": [280.0, 120.0, 22.0],
            "poblacion_referencia": [2100.0, 900.0, 2100.0],
        }
    )
    cw_ab = build_crosswalk_table(
        crosswalk_id="2007_2017",
        from_dataset_id="censo_2007",
        to_dataset_id="censo_2017",
        source_units=src_a,
        target_units=mid_b,
        spatial_overlaps=pl.DataFrame(
            schema={
                "source_geo_id": pl.String,
                "target_geo_id": pl.String,
                "area_interseccion": pl.Float64,
                "peso_area_source": pl.Float64,
            }
        ),
    )
    cw_bc = build_crosswalk_table(
        crosswalk_id="2017_2025",
        from_dataset_id="censo_2017",
        to_dataset_id="censo_2025",
        source_units=mid_b,
        target_units=tgt_c,
        spatial_overlaps=pl.DataFrame(
            {
                "source_geo_id": ["dist:180101", "dist:180101"],
                "target_geo_id": ["dist:180101", "dist:180107"],
                "area_interseccion": [280.0, 120.0],
                "peso_area_source": [0.7, 0.3],
            }
        ),
        normative_splits=pl.DataFrame(
            {
                "ubigeo_nuevo": ["180107"],
                "ubigeo_madre": ["180101"],
                "norma_legal": ["Ley N° 31216"],
            }
        ),
    )

    cw_ac = compose_crosswalks(cw_ab, cw_bc, new_crosswalk_id="2007_2025")
    validate_crosswalk_invariants(cw_ac)
    assert cw_ac.height == 3
    assert set(cw_ac["crosswalk_id"].to_list()) == {"2007_2025"}
    moq_targets = cw_ac.filter(pl.col("source_geo_id") == "dist:180101").sort("target_geo_id")
    assert moq_targets["peso_poblacional"].to_list() == pytest.approx([0.7, 0.3], abs=1e-9)

    with pytest.raises(ValueError, match="no produjo enlaces válidos"):
        compose_crosswalks(
            cw_ab.with_columns(pl.lit("censo_otro").alias("target_dataset_id")),
            cw_bc,
            new_crosswalk_id="2007_2025",
        )


def test_apply_crosswalk_mass_conservation_cagr_and_errors() -> None:
    """Verifica VER-01 §3.1: conservación D-05, CAGR exacto, Δpp, supresión y NO_COMPARABLE."""
    src_units, tgt_units, overlaps, norms = _make_sample_units()
    cw = build_crosswalk_table(
        crosswalk_id="2017_2025",
        from_dataset_id="censo_2017",
        to_dataset_id="censo_2025",
        source_units=src_units,
        target_units=tgt_units,
        spatial_overlaps=overlaps,
        normative_splits=norms,
    )

    df_2017 = pl.DataFrame(
        {
            "geo_id": [
                "dist:010101",
                "dist:150101",
                "dist:150201",
                "dist:180101",
                "dist:040101",
                "dist:040102",
                "dist:030604",
                "dist:030611",
            ],
            "num": [0.0, 1200.0, 5.0, 1500.0, 200.0, 400.0, 600.0, 400.0],
            "den": [100.0, 2000.0, 8.0, 3000.0, 500.0, 700.0, 1200.0, 800.0],
        }
    )
    df_2025 = pl.DataFrame(
        {
            "geo_id": [
                "dist:010101",
                "dist:270101",
                "dist:260201",
                "dist:180101",
                "dist:180107",
                "dist:040101",
                "dist:030604",
                "dist:030611",
                "dist:030612",
            ],
            "num": [40.0, 1470.0, 6.0, 1400.0, 630.0, 750.0, 520.0, 480.0, 300.0],
            "den": [120.0, 2100.0, 12.0, 2100.0, 900.0, 1250.0, 900.0, 700.0, 400.0],
        }
    )

    d_from = date(2017, 10, 22)
    d_to = date(2025, 9, 15)
    expected_years = decimal_year(d_to) - decimal_year(d_from)
    assert exact_years_between(d_from, d_to) == pytest.approx(expected_years, abs=1e-12)

    # 1. Modo fronteras_constantes (por defecto)
    res_const = apply_crosswalk(
        df_2017,
        df_2025,
        cw,
        crosswalk_id="2017_2025",
        from_dataset_id="censo_2017",
        to_dataset_id="censo_2025",
        metric_id="viv_agua_red_publica",
        from_date=d_from,
        to_date=d_to,
        comparability=ComparabilityLevel.HOMOLOGADA,
        mode=HarmonizationMode.FRONTERAS_CONSTANTES,
        crosswalk_warning="Cambio de fraseo de red pública 2017→2025.",
    )
    assert res_const.harmonization.mode == HarmonizationMode.FRONTERAS_CONSTANTES
    assert any("Cambio de fraseo" in w for w in res_const.warnings)
    assert any("omiten CAGR geométrico" in w for w in res_const.warnings)

    rows_by_id = {r.geo_id: r for r in res_const.rows}
    # Cero en base -> suppressed=False, cagr=None
    r_0101 = rows_by_id["harm:2017_2025:010101"]
    assert not r_0101.suppressed
    assert r_0101.cagr is None
    assert r_0101.delta_pp == pytest.approx((40.0 / 120.0 - 0.0) * 100.0, abs=1e-9)

    # Celda pequeña (den_from=8 < 10) suprimida
    r_1502 = rows_by_id["harm:2017_2025:150201"]
    assert r_1502.suppressed is True
    assert QualityFlag.SUPPRESSED in r_1502.quality_flags
    assert r_1502.num_from is None

    # Cálculo manual exacto para Moquegua + San Antonio (harm:2017_2025:180101)
    r_1801 = rows_by_id["harm:2017_2025:180101"]
    v1 = 1500.0 / 3000.0
    v2 = (1400.0 + 630.0) / (2100.0 + 900.0)
    expected_cagr = (v2 / v1) ** (1.0 / expected_years) - 1.0
    assert r_1801.value_from == pytest.approx(v1, abs=1e-9)
    assert r_1801.value_to == pytest.approx(v2, abs=1e-9)
    assert r_1801.delta_abs == pytest.approx(v2 - v1, abs=1e-9)
    assert r_1801.delta_pp == pytest.approx((v2 - v1) * 100.0, abs=1e-9)
    assert r_1801.cagr == pytest.approx(expected_cagr, abs=1e-9)

    # Conservación exacta de masa D-05 sobre distritos no suprimidos (min_cell=1)
    res_unmasked = apply_crosswalk(
        df_2017,
        df_2025,
        cw,
        crosswalk_id="2017_2025",
        from_dataset_id="censo_2017",
        to_dataset_id="censo_2025",
        metric_id="pob_total",
        from_date=d_from,
        to_date=d_to,
        comparability=ComparabilityLevel.EXACTA,
        mode=HarmonizationMode.FRONTERAS_CONSTANTES,
        is_proportion=False,
        min_cell=1,
    )
    assert sum(r.num_from or 0.0 for r in res_unmasked.rows) == pytest.approx(
        float(df_2017["num"].sum()), abs=1e-9
    )
    assert sum(r.den_from or 0.0 for r in res_unmasked.rows) == pytest.approx(
        float(df_2017["den"].sum()), abs=1e-9
    )
    assert sum(r.num_to or 0.0 for r in res_unmasked.rows) == pytest.approx(
        float(df_2025["num"].sum()), abs=1e-9
    )
    assert all(r.delta_pp is None for r in res_unmasked.rows)

    # 2. Modo reasignacion_espacial: también conserva masa exacta D-05
    res_re = apply_crosswalk(
        df_2017,
        df_2025,
        cw,
        crosswalk_id="2017_2025",
        from_dataset_id="censo_2017",
        to_dataset_id="censo_2025",
        metric_id="viv_agua_red_publica",
        from_date=d_from,
        to_date=d_to,
        comparability=ComparabilityLevel.EXACTA,
        mode=HarmonizationMode.REASIGNACION_ESPACIAL,
        min_cell=1,
    )
    re_by_id = {r.geo_id: r for r in res_re.rows}
    assert re_by_id["dist:180107"].num_from == pytest.approx(1500.0 * 0.3, abs=1e-9)
    assert re_by_id["dist:180101"].num_from == pytest.approx(1500.0 * 0.7, abs=1e-9)
    assert sum(r.num_from or 0.0 for r in res_re.rows) == pytest.approx(
        float(df_2017["num"].sum()), abs=1e-9
    )
    assert any("reasignada sobre límites" in w for w in res_re.warnings)

    # 3. Errores controlados SPEC-02 §5
    with pytest.raises(MetricNotComparableError):
        apply_crosswalk(
            df_2017,
            df_2025,
            cw,
            crosswalk_id="2017_2025",
            from_dataset_id="censo_2017",
            to_dataset_id="censo_2025",
            metric_id="pob_con_discapacidad",
            from_date=d_from,
            to_date=d_to,
            comparability=ComparabilityLevel.NO_COMPARABLE,
        )

    with pytest.raises(AnalysisPreconditionFailedError, match="REASSIGNMENT_NOT_SUPPORTED"):
        apply_crosswalk(
            df_2025,
            df_2017,
            cw,
            crosswalk_id="2017_2025",
            from_dataset_id="censo_2025",
            to_dataset_id="censo_2017",
            metric_id="viv_agua_red_publica",
            from_date=d_from,
            to_date=d_to,
            comparability=ComparabilityLevel.EXACTA,
            mode=HarmonizationMode.REASIGNACION_ESPACIAL,
        )

    with pytest.raises(CrosswalkNotAvailableError):
        apply_crosswalk(
            df_2017,
            df_2025,
            cw,
            crosswalk_id="1993_2007",
            from_dataset_id="censo_1993",
            to_dataset_id="censo_2007",
            metric_id="viv_agua_red_publica",
            from_date=d_from,
            to_date=d_to,
            comparability=ComparabilityLevel.EXACTA,
        )

    with pytest.raises(AnalysisPreconditionFailedError, match="REASSIGNMENT_NOT_SUPPORTED"):
        apply_crosswalk(
            df_2017,
            df_2025,
            cw,
            crosswalk_id="2017_2025",
            from_dataset_id="censo_2017",
            to_dataset_id="censo_2025",
            metric_id="viv_agua_red_publica",
            from_date=d_from,
            to_date=d_to,
            comparability=ComparabilityLevel.EXACTA,
            mode=HarmonizationMode.REASIGNACION_ESPACIAL,
            weight_col="peso_inexistente",  # type: ignore[arg-type]
        )

    with pytest.raises(AnalysisPreconditionFailedError, match="posterior a la fecha origen"):
        exact_years_between(d_to, d_from)


def test_build_harmonization_artifacts_synthetic_geoparquet(tmp_path: Path) -> None:
    """Verifica construcción GeoParquet armonizado (disolución y sanado de escisiones)."""
    staging = tmp_path / "staging"
    release_dir = tmp_path / "release" / "dr-test"
    (staging / "censo_2017" / "geo").mkdir(parents=True)
    (staging / "censo_2025" / "geo").mkdir(parents=True)
    release_dir.mkdir(parents=True)
    (release_dir / "manifest.json").write_text(
        json.dumps({"schema_version": "1.0.0", "release_id": "dr-test", "datasets": {}}),
        encoding="utf-8",
    )

    sq_lima = Polygon([(-77.05, -12.06), (-77.03, -12.06), (-77.03, -12.04), (-77.05, -12.04)])
    sq_moq_full = Polygon([(-71.00, -17.20), (-70.90, -17.20), (-70.90, -17.10), (-71.00, -17.10)])
    sq_moq_rem = Polygon([(-71.00, -17.20), (-70.93, -17.20), (-70.93, -17.10), (-71.00, -17.10)])
    sq_san_ant = Polygon([(-70.93, -17.20), (-70.90, -17.20), (-70.90, -17.10), (-70.93, -17.10)])
    sq_perene = Polygon([(-75.25, -10.95), (-75.20, -10.95), (-75.20, -10.90), (-75.25, -10.90)])

    gdf_2017 = gpd.GeoDataFrame(
        {
            "geo_id": ["dist:150101", "dist:180101", "dist:120302"],
            "geo_level": ["distrito", "distrito", "distrito"],
            "codigo": ["150101", "180101", "120302"],
            "nombre": ["Lima", "Moquegua", "Perene"],
            "geometry": [sq_lima, sq_moq_rem, sq_perene],  # hueco escindido en cartografía base
        },
        geometry="geometry",
        crs="EPSG:4326",
    )
    gdf_2017["area_km2"] = gdf_2017.to_crs("EPSG:6933").geometry.area / 1_000_000.0
    gdf_2017.to_parquet(staging / "censo_2017" / "geo" / "unidades_geograficas.geoparquet")

    gdf_2025 = gpd.GeoDataFrame(
        {
            "geo_id": ["dist:270101", "dist:180101", "dist:180107", "dist:120302"],
            "geo_level": ["distrito", "distrito", "distrito", "distrito"],
            "codigo": ["270101", "180101", "180107", "120302"],
            "nombre": ["Lima", "Moquegua", "San Antonio", "Perene"],
            "geometry": [sq_lima, sq_moq_rem, sq_san_ant, sq_perene],
        },
        geometry="geometry",
        crs="EPSG:4326",
    )
    gdf_2025["area_km2"] = gdf_2025.to_crs("EPSG:6933").geometry.area / 1_000_000.0
    gdf_2025.to_parquet(staging / "censo_2025" / "geo" / "unidades_geograficas.geoparquet")

    pl.DataFrame(
        {
            "ubigeo_inei": ["150101", "180101", "120302"],
            "nombre": ["Lima", "Moquegua", "Perene"],
            "poblacion_censada": [268000, 65000, 50000],
        }
    ).write_parquet(staging / "censo_2017" / "control_distritos.parquet")
    pl.DataFrame(
        {
            "ubigeo_inei": ["270101", "180101", "180107", "120302", "120307"],
            "nombre": ["Lima", "Moquegua", "San Antonio", "Perene", "Sangani"],
            "poblacion_censada": [275000, 45000, 22000, 38000, 14000],
        }
    ).write_parquet(staging / "censo_2025" / "control_distritos.parquet")

    normas_csv = tmp_path / "normas.csv"
    normas_csv.write_text(
        "ubigeo_nuevo,nombre_nuevo,ubigeo_madre,nombre_madre,norma_legal,fecha_publicacion,tipo_cambio,observaciones\n"
        "180107,San Antonio,180101,Moquegua,Ley N° 31216,2021-06-15,escision,Escisión Moquegua\n"
        "120307,Sangani,120302,Perene,Ley N° 32729,2025-07-15,escision,Sin polígono GPKG\n",
        encoding="utf-8",
    )

    res = build_harmonization_artifacts(
        "censo_2017",
        "censo_2025",
        crosswalk_id="2017_2025",
        staging_root=staging,
        release_dir=release_dir,
        normas_csv=normas_csv,
        use_sedonadb=False,
        build_tiles=False,
    )

    assert res.engine == "shapely_pyproj"
    assert res.source_districts == 3
    assert res.target_districts == 5
    assert res.clusters == 3
    assert math.isfinite(res.crosswalk_rows) and res.crosswalk_rows == 5
    assert (release_dir / "harmonization" / "ubigeo_crosswalk.parquet").is_file()
    assert (release_dir / "harmonization" / "unidades_armonizadas_2017_2025.geoparquet").is_file()

    harm_gdf = gpd.read_parquet(res.geoparquet_path)
    moq_row = harm_gdf.loc[harm_gdf["geo_id"] == "harm:2017_2025:180101"].iloc[0]
    full_area_km2 = (
        gpd.GeoSeries([sq_moq_full], crs="EPSG:4326").to_crs("EPSG:6933").area.iloc[0] / 1e6
    )
    assert float(moq_row["area_km2"]) == pytest.approx(float(full_area_km2), rel=1e-4)

    manifest = json.loads((release_dir / "manifest.json").read_text(encoding="utf-8"))
    assert "harmonization/ubigeo_crosswalk.parquet" in manifest["harmonization"]
