"""Pruebas unitarias, Monte Carlo y de islas para `geoquipu_stats_spatial` [VER-01 §3.2]."""

from __future__ import annotations

import json
from pathlib import Path

import geopandas as gpd
import libpysal
import numpy as np
import polars as pl
import pytest
from shapely.geometry import box

from geoquipu_core import (
    AnalysisContext,
    AnalysisPreconditionFailedError,
    AnalysisTooLargeError,
)
from geoquipu_stats_spatial import (
    LisaParams,
    MoranGlobalParams,
    WeightsSpec,
    build_weights_from_geodataframe,
    estimate_spatial_cost,
    lisa_local,
    moran_global,
    parse_gal_text,
    prepare_weights,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures"
GOLDEN_DIR = REPO_ROOT / "tests" / "golden"


def _make_grid_gdf(rows: int = 6, cols: int = 6) -> gpd.GeoDataFrame:
    records: list[dict[str, object]] = []
    geoms = []
    # Coordenadas métricas UTM simuladas centradas en Lima para probar contigüidad y distancia
    base_x = 280_000.0
    base_y = 8_660_000.0
    step = 10_000.0  # 10 km por celda
    for r in range(rows):
        for c in range(cols):
            gid = f"cell:{r:02d}_{c:02d}"
            checker = 1.0 if (r + c) % 2 == 0 else 0.0
            gradient = float(r + c)
            records.append(
                {
                    "geo_id": gid,
                    "nombre": gid,
                    "checker": checker,
                    "gradient": gradient,
                }
            )
            geoms.append(
                box(
                    base_x + c * step,
                    base_y + r * step,
                    base_x + (c + 1) * step,
                    base_y + (r + 1) * step,
                )
            )
    return gpd.GeoDataFrame(records, geometry=geoms, crs="EPSG:32718")


def test_parse_gal_text_and_geodataframe_weights() -> None:
    gal_text = (FIXTURES_DIR / "moq_cusco_distrito_queen.gal").read_text(encoding="utf-8")
    w = parse_gal_text(gal_text)
    assert w.n == 132
    assert len(w.islands) == 0

    grid = _make_grid_gdf(6, 6)
    w_queen = build_weights_from_geodataframe(grid, WeightsSpec(type="queen"))
    w_rook = build_weights_from_geodataframe(grid, WeightsSpec(type="rook"))
    w_knn = build_weights_from_geodataframe(grid, WeightsSpec(type="knn", k=4))
    w_dist = build_weights_from_geodataframe(
        grid, WeightsSpec(type="distance_band", distance_km=12.0)
    )
    assert w_queen.n == 36 and w_rook.n == 36
    # En grilla 6x6 Queen tiene hasta 8 vecinos y Rook hasta 4
    assert max(w_queen.cardinalities.values()) == 8
    assert max(w_rook.cardinalities.values()) == 4
    assert all(c == 4 for c in w_knn.cardinalities.values())
    assert min(w_dist.cardinalities.values()) >= 2

    with pytest.raises(AnalysisPreconditionFailedError):
        parse_gal_text("")
    with pytest.raises(AnalysisPreconditionFailedError):
        parse_gal_text("bad header\n")


def test_moran_checkerboard_and_gradient_synthetic() -> None:
    """VER-01 S-03: tablero de ajedrez (I < 0) y gradiente espacial (I > 0)."""
    grid = _make_grid_gdf(6, 6)
    w = libpysal.weights.lat2W(6, 6)
    ids = grid["geo_id"].tolist()
    neighbors = {ids[i]: [ids[j] for j in w.neighbors[i]] for i in range(len(ids))}
    w_named = libpysal.weights.W(neighbors, id_order=ids, silence_warnings=True)
    ctx = AnalysisContext(weights=w_named, geo_level="celda")

    res_chk = moran_global(
        grid,
        MoranGlobalParams(value_col="checker", permutations=199, seed=42),
        context=ctx,
    )
    assert res_chk.summary.moran_i < -0.8
    assert res_chk.summary.p_sim is not None and res_chk.summary.p_sim <= 0.01
    assert len(res_chk.values) == 36

    res_grad = moran_global(
        grid,
        MoranGlobalParams(value_col="gradient", permutations=199, seed=42),
        context=ctx,
    )
    assert res_grad.summary.moran_i > 0.7
    assert res_grad.summary.p_sim is not None and res_grad.summary.p_sim <= 0.01

    lisa_grad = lisa_local(
        grid,
        LisaParams(value_col="gradient", permutations=499, apply_fdr=True, seed=42),
        context=ctx,
    )
    assert lisa_grad.summary.cluster_counts["HH"] > 0
    assert lisa_grad.summary.cluster_counts["LL"] > 0
    assert any("Falacia ecológica" in w_msg for w_msg in lisa_grad.warnings)
    assert any("Benjamini-Hochberg" in w_msg for w_msg in lisa_grad.warnings)


def test_moran_and_lisa_match_golden_fixture() -> None:
    """VER-01 S-03: paridad exacta contra golden Moquegua + Cusco con seed=42 y FDR."""
    df = pl.read_parquet(FIXTURES_DIR / "moq_cusco_distritos_2017.parquet").with_columns(
        (pl.col("hogares") / pl.col("pob_censada")).alias("ratio_hogar")
    )
    gal_text = (FIXTURES_DIR / "moq_cusco_distrito_queen.gal").read_text(encoding="utf-8")
    golden = json.loads((GOLDEN_DIR / "moran_lisa_golden.json").read_text(encoding="utf-8"))

    res_m = moran_global(
        df,
        MoranGlobalParams(value_col="ratio_hogar", gal_text=gal_text, permutations=999, seed=42),
    )
    assert res_m.summary.moran_i == pytest.approx(golden["moran_i"], abs=1e-9)
    assert res_m.summary.expected_i == pytest.approx(golden["expected_i"], abs=1e-9)
    assert res_m.summary.z_sim == pytest.approx(golden["z_sim"], abs=1e-9)
    assert res_m.summary.p_sim == pytest.approx(golden["p_sim"], abs=1e-9)
    assert res_m.provenance.spatial_weights is not None
    assert res_m.provenance.spatial_weights.n_islands == 0

    res_l = lisa_local(
        df,
        LisaParams(value_col="ratio_hogar", gal_text=gal_text, permutations=999, seed=42),
    )
    by_id = {row.geo_id: row for row in res_l.values}
    for exp in golden["rows"]:
        row = by_id[exp["geo_id"]]
        assert row.local_i == pytest.approx(exp["local_i"], abs=1e-9)
        assert row.p_sim == pytest.approx(exp["p_sim"], abs=1e-9)
        assert row.p_fdr == pytest.approx(exp["p_fdr"], abs=1e-9)
        expected_quad = exp["raw_quadrant"] if exp["p_fdr"] < 0.05 else 0
        assert row.quadrant == expected_quad


def test_lisa_fdr_controls_false_positives_over_200_null_simulations() -> None:
    """VER-01 S-04: bajo 200 simulaciones sin patrón espacial, falsos positivos FDR <= 5 %."""
    rng = np.random.default_rng(2026)
    n_rows, n_cols = 6, 6
    n_units = n_rows * n_cols
    w = libpysal.weights.lat2W(n_rows, n_cols)
    ids = [f"u:{i:02d}" for i in range(n_units)]
    neighbors = {ids[i]: [ids[j] for j in w.neighbors[i]] for i in range(n_units)}
    w_named = libpysal.weights.W(neighbors, id_order=ids, silence_warnings=True)
    ctx = AnalysisContext(weights=w_named, geo_level="celda")
    params = LisaParams(value_col="value", permutations=199, alpha=0.05, apply_fdr=True, seed=42)

    total_units = 0
    total_false_positives = 0
    sims_with_any_fp = 0

    for sim in range(200):
        noise = rng.standard_normal(n_units)
        frame = pl.DataFrame({"geo_id": ids, "value": noise.tolist()})
        res = lisa_local(frame, params.model_copy(update={"seed": 42 + sim}), context=ctx)
        total_units += res.summary.n_valid
        total_false_positives += res.summary.n_significant
        if res.summary.n_significant > 0:
            sims_with_any_fp += 1

    fp_unit_rate = total_false_positives / total_units
    fwer = sims_with_any_fp / 200.0
    assert fp_unit_rate <= 0.05
    assert fwer <= 0.05


def test_real_titicaca_islands_drop_and_knn1_policies() -> None:
    """VER-01 S-05: islas reales del Lago Titicaca (210103 y 211302) bajo drop y knn1 sin NaN."""
    df = pl.read_parquet(FIXTURES_DIR / "puno_islands_queen.parquet").with_columns(
        (pl.col("hogares") / pl.col("pob_censada")).alias("ratio_hogar")
    )
    gal_text = (FIXTURES_DIR / "puno_islands_queen.gal").read_text(encoding="utf-8")

    res_drop = lisa_local(
        df,
        LisaParams(
            value_col="ratio_hogar",
            gal_text=gal_text,
            weights=WeightsSpec(type="gal", islands_policy="drop"),
            permutations=199,
            seed=42,
        ),
    )
    assert res_drop.summary.n_islands_initial == 2
    assert res_drop.summary.n_islands_final == 0
    assert res_drop.summary.n_valid == 108
    assert all(np.isfinite(row.local_i) and np.isfinite(row.p_fdr) for row in res_drop.values)

    res_knn1 = lisa_local(
        df,
        LisaParams(
            value_col="ratio_hogar",
            gal_text=gal_text,
            weights=WeightsSpec(type="gal", islands_policy="knn1"),
            permutations=199,
            seed=42,
        ),
    )
    assert res_knn1.summary.n_islands_initial == 2
    assert res_knn1.summary.n_islands_final == 0
    assert res_knn1.summary.n_valid == 110
    island_flags = {row.geo_id: row.is_island for row in res_knn1.values}
    assert island_flags["dist:210103"] is True
    assert island_flags["dist:211302"] is True
    assert all(np.isfinite(row.local_i) and np.isfinite(row.p_fdr) for row in res_knn1.values)

    res_moran_knn1 = moran_global(
        df,
        MoranGlobalParams(
            value_col="ratio_hogar",
            gal_text=gal_text,
            weights=WeightsSpec(type="gal", islands_policy="knn1"),
            permutations=199,
            seed=42,
        ),
    )
    assert np.isfinite(res_moran_knn1.summary.moran_i)
    assert res_moran_knn1.summary.n_islands_initial == 2
    assert res_moran_knn1.summary.n_islands_final == 0

    # Sin coordenadas lon/lat ni geometrías, knn1 con islas debe fallar explícitamente
    df_no_coords = df.drop(["lon", "lat"])
    with pytest.raises(AnalysisPreconditionFailedError):
        prepare_weights(
            df_no_coords["geo_id"].to_list(),
            WeightsSpec(type="gal", islands_policy="knn1"),
            gal_text=gal_text,
        )


def test_spatial_preconditions_and_cost_thresholds() -> None:
    # Moquegua tiene 20 distritos (< 30): debe fallar con AnalysisPreconditionFailedError
    df_moq = (
        pl.read_parquet(FIXTURES_DIR / "moq_cusco_distritos_2017.parquet")
        .filter(pl.col("cod_dpto") == "18")
        .with_columns((pl.col("hogares") / pl.col("pob_censada")).alias("ratio"))
    )
    with pytest.raises(AnalysisPreconditionFailedError):
        moran_global(
            df_moq,
            MoranGlobalParams(value_col="ratio", weights=WeightsSpec(type="knn", k=4)),
        )
    with pytest.raises(AnalysisPreconditionFailedError):
        lisa_local(df_moq, LisaParams(value_col="ratio", weights=WeightsSpec(type="knn", k=4)))

    # Varianza cero en >= 30 unidades -> precondición
    grid_const = _make_grid_gdf(6, 6)
    grid_const["const"] = 1.0
    with pytest.raises(AnalysisPreconditionFailedError):
        moran_global(
            grid_const,
            MoranGlobalParams(value_col="const", weights=WeightsSpec(type="queen")),
        )

    # FDR desactivado agrega advertencia explícita
    lisa_nofdr = lisa_local(
        _make_grid_gdf(6, 6),
        LisaParams(
            value_col="gradient",
            weights=WeightsSpec(type="queen"),
            apply_fdr=False,
            permutations=99,
        ),
    )
    assert any("FDR desactivada" in w_msg for w_msg in lisa_nofdr.warnings)

    # Costos sincronos, job y AnalysisTooLargeError
    assert estimate_spatial_cost("moran_global", 5_000).mode == "sync"
    assert estimate_spatial_cost("moran_global", 5_001).mode == "job"
    with pytest.raises(AnalysisTooLargeError):
        estimate_spatial_cost("lisa_local", 250_001)
    with pytest.raises(AnalysisPreconditionFailedError):
        estimate_spatial_cost("invalida", 10)


def test_lon_lat_weights_suppression_and_gal_edge_cases() -> None:
    df = pl.read_parquet(FIXTURES_DIR / "moq_cusco_distritos_2017.parquet").with_columns(
        (pl.col("hogares") / pl.col("pob_censada")).alias("ratio_hogar")
    )

    # Pesos KNN y DistanceBand desde lon/lat en tabla Polars (sin GeoDataFrame)
    res_knn = moran_global(
        df,
        MoranGlobalParams(
            value_col="ratio_hogar",
            weights=WeightsSpec(type="knn", k=5),
            permutations=99,
            seed=42,
        ),
    )
    assert res_knn.summary.weights_type == "knn"
    assert res_knn.summary.n_valid == 132

    res_db = moran_global(
        df,
        MoranGlobalParams(
            value_col="ratio_hogar",
            weights=WeightsSpec(type="distance_band", distance_km=120.0, islands_policy="knn1"),
            permutations=99,
            seed=42,
        ),
    )
    assert res_db.summary.weights_type == "distance_band"
    assert np.isfinite(res_db.summary.moran_i)

    with pytest.raises(AnalysisPreconditionFailedError):
        moran_global(
            df,
            MoranGlobalParams(
                value_col="ratio_hogar",
                weights=WeightsSpec(type="distance_band", distance_km=None),
            ),
        )

    # Exclusión automática por secreto estadístico (den < min_cell) y valores None/NaN
    noisy = df.with_row_index("idx").with_columns(
        pl.when(pl.col("idx") == 0).then(5).otherwise(pl.col("pob_censada")).alias("den"),
        pl.when(pl.col("idx") == 1).then(None).otherwise(pl.col("ratio_hogar")).alias("val_nulo"),
    )
    gal_text = (FIXTURES_DIR / "moq_cusco_distrito_queen.gal").read_text(encoding="utf-8")
    res_filt = moran_global(
        noisy,
        MoranGlobalParams(
            value_col="val_nulo",
            den_col="den",
            gal_text=gal_text,
            weights=WeightsSpec(type="gal", islands_policy="knn1"),
            permutations=99,
        ),
        context=AnalysisContext(min_cell=10),
    )
    assert res_filt.summary.n_suppressed == 1
    assert res_filt.summary.n_valid == 130
    assert any("suprim" in w_msg or "excluidas" in w_msg for w_msg in res_filt.warnings)

    # Parseo de GAL con encabezado compacto e isla explícita (k=0)
    wrapped_gal = "0 3\na 1\nb\nb 1\na\nc 0\n\n"
    w_parsed = parse_gal_text(wrapped_gal)
    assert w_parsed.islands == ["c"]

    with pytest.raises(AnalysisPreconditionFailedError):
        parse_gal_text("0 2\na 3\nb\n")
    with pytest.raises(AnalysisPreconditionFailedError):
        prepare_weights(["a", "a"], WeightsSpec(type="knn"), lon_lat_by_id={"a": (-77.0, -12.0)})
