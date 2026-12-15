"""Pruebas de integración OLAP contra ClickHouse real (`IMPL-01 §2.6`)."""

from __future__ import annotations

import json
import os
import socket
from pathlib import Path
from typing import Any

import clickhouse_connect
import geopandas as gpd
import polars as pl
import pytest
from clickhouse_connect.driver.exceptions import DatabaseError
from shapely.geometry import box

from geoquipu_etl.geo import build_geographies
from geoquipu_etl.publish import load_release_to_clickhouse, publish_dataset_release, qa_release
from geoquipu_etl.transform import (
    apply_derived_columns,
    build_aggregates,
    ensure_composite_keys_and_geo_ids,
    write_partitioned_microdata,
)

TEST_DB = "geoquipu_test_olap"


def _clickhouse_is_reachable(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.6):
            return True
    except OSError:
        return False


def _prepare_dataset_stage(
    base_dir: Path,
    *,
    dataset_id: str,
    personas_rows: int,
) -> tuple[Path, pl.DataFrame]:
    staging_dir = base_dir / "staging" / dataset_id
    carto_dir = base_dir / "gpkg" / dataset_id
    carto_dir.mkdir(parents=True, exist_ok=True)

    gpd.GeoDataFrame(
        {
            "ccdd": ["18"],
            "nombdep": ["MOQUEGUA"],
            "fuente": ["INEI"],
            "geometry": [box(-71.2, -17.3, -70.7, -16.9)],
        },
        crs="EPSG:4326",
    ).to_file(carto_dir / "DEPARTAMENTO.gpkg", layer="DEPARTAMENTO", driver="GPKG")

    gpd.GeoDataFrame(
        {
            "ccdd": ["18"],
            "ccpp": ["01"],
            "nombprov": ["MARISCAL NIETO"],
            "fuente": ["INEI"],
            "nombdep": ["MOQUEGUA"],
            "geometry": [box(-71.2, -17.3, -70.7, -16.9)],
        },
        crs="EPSG:4326",
    ).to_file(carto_dir / "PROVINCIA.gpkg", layer="PROVINCIA", driver="GPKG")

    gpd.GeoDataFrame(
        {
            "ccdd": ["18", "18"],
            "ccpp": ["01", "01"],
            "ccdi": ["01", "02"],
            "ubigeo": ["180101", "180102"],
            "nombdist": ["MOQUEGUA", "CARUMAS"],
            "fuente": ["INEI", "INEI"],
            "nombdep": ["MOQUEGUA", "MOQUEGUA"],
            "nombprov": ["MARISCAL NIETO", "MARISCAL NIETO"],
            "geometry": [
                box(-71.2, -17.3, -70.95, -16.9),
                box(-70.95, -17.3, -70.7, -16.9),
            ],
        },
        crs="EPSG:4326",
    ).to_file(carto_dir / "DISTRITO.gpkg", layer="DISTRITO", driver="GPKG")

    ctrl_df = pl.DataFrame(
        {
            "dataset_id": [dataset_id, dataset_id],
            "geo_level": ["distrito", "distrito"],
            "ubigeo_inei": ["180101", "180102"],
            "nombre": ["Moquegua", "Carumas"],
            "viviendas_empadronadas": [1, 1],
            "hogares": [1, 1],
            "poblacion_censada": [personas_rows - 1, 1],
            "fuente": ["test", "test"],
        }
    )
    (staging_dir).mkdir(parents=True, exist_ok=True)
    ctrl_df.write_parquet(staging_dir / "control_distritos.parquet")

    dict_dir = staging_dir / "dict"
    dict_dir.mkdir(parents=True, exist_ok=True)
    pl.DataFrame(
        {
            "dataset_id": [dataset_id, dataset_id],
            "tabla": ["personas", "personas"],
            "nombre_variable": ["c5p2", "c5p2"],
            "valor_codigo": ["1", "2"],
            "etiqueta_categoria": ["Hombre", "Mujer"],
            "es_valor_perdido": [False, False],
        }
    ).write_parquet(dict_dir / "codigos_variables.parquet")

    build_geographies(
        dataset_id,
        carto_dir=carto_dir,
        output_dir=staging_dir / "geo",
        control_distritos=ctrl_df,
        require_complete_coverage=True,
    )

    extra_rows = max(personas_rows - 2, 0)
    per_ubigeos = ["180101"] * (1 + extra_rows) + ["180102"]
    per_ids = [str(i + 1) for i in range(1 + extra_rows)] + ["1"]
    per_vivs = ["0001"] * (1 + extra_rows) + ["0002"]
    per_sex = ["1"] + ["2"] * extra_rows + ["1"]
    per_age = [12, *[30] * extra_rows, 40]
    per_lit = ["1"] * (1 + extra_rows) + ["2"]

    raw_tables = {
        "viviendas": pl.DataFrame(
            {
                "ubigeo": ["180101", "180102"],
                "ccdd": ["18", "18"],
                "id_vivienda": ["0001", "0002"],
                "varea": ["1", "2"],
                "c2p1": ["1", "1"],
                "c2p2": ["1", "1"],
            }
        ),
        "hogares": pl.DataFrame(
            {
                "ubigeo": ["180101", "180102"],
                "ccdd": ["18", "18"],
                "id_vivienda": ["0001", "0002"],
                "id_hogar": ["1", "1"],
            }
        ),
        "personas": pl.DataFrame(
            {
                "ubigeo": per_ubigeos,
                "ccdd": ["18"] * len(per_ubigeos),
                "id_vivienda": per_vivs,
                "id_hogar": ["1"] * len(per_ubigeos),
                "id_persona": per_ids,
                "c5p2": per_sex[: len(per_ubigeos)],
                "c5p41": per_age[: len(per_ubigeos)],
                "c5p12": per_lit[: len(per_ubigeos)],
            }
        ),
    }
    norm = ensure_composite_keys_and_geo_ids(raw_tables)
    enriched = {t: apply_derived_columns(df, t, dataset_id) for t, df in norm.items()}
    write_partitioned_microdata(enriched, staging_dir / "micro")

    build_aggregates(
        dataset_id,
        staging_dir=staging_dir,
        ccdd_filter="18",
        control_distritos=ctrl_df,
    )
    return staging_dir, ctrl_df


def test_clickhouse_olap_flat_dictionaries_idempotency_and_readonly(tmp_path: Path) -> None:
    host = os.environ.get("CLICKHOUSE_HOST", "127.0.0.1")
    port = int(os.environ.get("CLICKHOUSE_PORT", "8123"))
    if not _clickhouse_is_reachable(host, port):
        pytest.skip(f"ClickHouse no está accesible en {host}:{port}")

    etl_user = os.environ.get("CLICKHOUSE_ETL_USER", "geoquipu_etl")
    etl_pwd = os.environ.get("CLICKHOUSE_ETL_PASSWORD", "change_me_etl")
    ro_user = os.environ.get("CLICKHOUSE_USER", "geoquipu_ro")
    ro_pwd = os.environ.get("CLICKHOUSE_PASSWORD", "change_me_ro")

    admin_client: Any = clickhouse_connect.get_client(
        host=host,
        port=port,
        username=etl_user,
        password=etl_pwd,
    )
    admin_client.command(f"DROP DATABASE IF EXISTS {TEST_DB}")

    try:
        release_dir = tmp_path / "release" / "dr-test-olap"
        s17, ctrl17 = _prepare_dataset_stage(tmp_path, dataset_id="censo_2017", personas_rows=3)
        publish_dataset_release(
            "censo_2017",
            release_id="dr-test-olap",
            staging_dir=s17,
            release_dir=release_dir,
            ccdd_filter="18",
        )

        # Carga 1 y carga 2 para verificar idempotencia de partición por dataset_id
        res1 = load_release_to_clickhouse(
            "censo_2017",
            release_dir=release_dir,
            database=TEST_DB,
            host=host,
            port=port,
            user=etl_user,
            password=etl_pwd,
        )
        res2 = load_release_to_clickhouse(
            "censo_2017",
            release_dir=release_dir,
            database=TEST_DB,
            host=host,
            port=port,
            user=etl_user,
            password=etl_pwd,
        )
        assert res1.loaded_tables == res2.loaded_tables
        assert res2.loaded_tables["personas_flat"] == 3
        assert res2.loaded_tables["hogares_flat"] == 2
        assert res2.loaded_tables["viviendas"] == 2

        # Cargar un segundo operativo distinto sin contaminar censo_2017
        s25, ctrl25 = _prepare_dataset_stage(tmp_path, dataset_id="censo_2025", personas_rows=4)
        publish_dataset_release(
            "censo_2025",
            release_id="dr-test-olap",
            staging_dir=s25,
            release_dir=release_dir,
            ccdd_filter="18",
        )
        load_release_to_clickhouse(
            "censo_2025",
            release_dir=release_dir,
            database=TEST_DB,
            host=host,
            port=port,
            user=etl_user,
            password=etl_pwd,
        )

        qa17 = qa_release(
            "censo_2017",
            release_dir=release_dir,
            ccdd_filter="18",
            check_clickhouse=True,
            database=TEST_DB,
            host=host,
            port=port,
            ro_user=ro_user,
            ro_password=ro_pwd,
            control_distritos=ctrl17,
        )
        assert qa17.parquet_exact_match is True
        assert qa17.clickhouse_exact_match is True

        qa25 = qa_release(
            "censo_2025",
            release_dir=release_dir,
            ccdd_filter="18",
            check_clickhouse=True,
            database=TEST_DB,
            host=host,
            port=port,
            ro_user=ro_user,
            ro_password=ro_pwd,
            control_distritos=ctrl25,
        )
        assert qa25.parquet_exact_match is True
        assert qa25.clickhouse_exact_match is True

        # Verificar consultas de usuario de solo lectura (geoquipu_ro) y dictionaries
        ro_client: Any = clickhouse_connect.get_client(
            host=host,
            port=port,
            username=ro_user,
            password=ro_pwd,
        )
        counts_by_ds = ro_client.query(
            f"""
            SELECT dataset_id, count()
            FROM {TEST_DB}.personas_flat
            GROUP BY dataset_id
            ORDER BY dataset_id
            """
        ).result_rows
        assert counts_by_ds == [("censo_2017", 3), ("censo_2025", 4)]

        sample_attrs = ro_client.query(
            f"""
            SELECT
                attrs_json,
                dictGet('{TEST_DB}.dict_territorios', 'nombre', ('censo_2017', geo_id)) AS nom,
                dictGet(
                    '{TEST_DB}.dict_codigos_variables',
                    'etiqueta_categoria',
                    ('censo_2017', 'personas', 'c5p2', '1')
                ) AS sexo_lbl
            FROM {TEST_DB}.personas_flat
            WHERE dataset_id = 'censo_2017' AND ubigeo = '180101'
            LIMIT 1
            """
        ).result_rows
        assert len(sample_attrs) == 1
        raw_attrs = json.loads(str(sample_attrs[0][0]))
        assert raw_attrs["c5p2"] == "1"
        assert sample_attrs[0][1] == "Moquegua"
        assert sample_attrs[0][2] == "Hombre"

        # Verificar que geoquipu_ro no pueda mutar datos (readonly=1)
        with pytest.raises(DatabaseError):
            ro_client.command(
                f"DELETE FROM {TEST_DB}.personas_flat WHERE dataset_id = 'censo_2017'"
            )
    finally:
        admin_client.command(f"DROP DATABASE IF EXISTS {TEST_DB}")


def test_clickhouse_semantic_parity_microdata_vs_aggregated(tmp_path: Path) -> None:
    """Verifica paridad exacta ClickHouse microdata vs aggregated vs DuckDB (`DoD 2.2/2.3`)."""
    import duckdb

    from geoquipu_core import GeoLevel
    from geoquipu_semantic import (
        execute_metric_clickhouse,
        execute_metric_duckdb,
        load_catalog,
    )

    host = os.environ.get("CLICKHOUSE_HOST", "127.0.0.1")
    port = int(os.environ.get("CLICKHOUSE_PORT", "8123"))
    if not _clickhouse_is_reachable(host, port):
        pytest.skip(f"ClickHouse no está accesible en {host}:{port}")

    etl_user = os.environ.get("CLICKHOUSE_ETL_USER", "geoquipu_etl")
    etl_pwd = os.environ.get("CLICKHOUSE_ETL_PASSWORD", "change_me_etl")
    ro_user = os.environ.get("CLICKHOUSE_USER", "geoquipu_ro")
    ro_pwd = os.environ.get("CLICKHOUSE_PASSWORD", "change_me_ro")

    parity_db = f"{TEST_DB}_semantic"
    admin_client: Any = clickhouse_connect.get_client(
        host=host, port=port, username=etl_user, password=etl_pwd
    )
    admin_client.command(f"DROP DATABASE IF EXISTS {parity_db}")

    try:
        base_dir = tmp_path
        staging_dir = base_dir / "staging" / "censo_2017"
        carto_dir = base_dir / "gpkg" / "censo_2017"
        carto_dir.mkdir(parents=True, exist_ok=True)
        bbox = [box(-71.2, -17.3, -70.7, -16.9)]
        gpd.GeoDataFrame(
            {"ccdd": ["18"], "nombdep": ["MOQUEGUA"], "fuente": ["INEI"], "geometry": bbox},
            crs="EPSG:4326",
        ).to_file(carto_dir / "DEPARTAMENTO.gpkg", layer="DEPARTAMENTO", driver="GPKG")
        gpd.GeoDataFrame(
            {
                "ccdd": ["18"],
                "ccpp": ["01"],
                "nombprov": ["MARISCAL NIETO"],
                "fuente": ["INEI"],
                "nombdep": ["MOQUEGUA"],
                "geometry": bbox,
            },
            crs="EPSG:4326",
        ).to_file(carto_dir / "PROVINCIA.gpkg", layer="PROVINCIA", driver="GPKG")
        gpd.GeoDataFrame(
            {
                "ccdd": ["18"],
                "ccpp": ["01"],
                "ccdi": ["01"],
                "ubigeo": ["180101"],
                "nombdist": ["MOQUEGUA"],
                "fuente": ["INEI"],
                "nombdep": ["MOQUEGUA"],
                "nombprov": ["MARISCAL NIETO"],
                "geometry": bbox,
            },
            crs="EPSG:4326",
        ).to_file(carto_dir / "DISTRITO.gpkg", layer="DISTRITO", driver="GPKG")

        n_viv = 15
        n_per = 45
        ctrl_df = pl.DataFrame(
            {
                "dataset_id": ["censo_2017"],
                "geo_level": ["distrito"],
                "ubigeo_inei": ["180101"],
                "nombre": ["Moquegua"],
                "viviendas_empadronadas": [n_viv],
                "hogares": [n_viv],
                "poblacion_censada": [n_per],
                "fuente": ["test"],
            }
        )
        staging_dir.mkdir(parents=True, exist_ok=True)
        ctrl_df.write_parquet(staging_dir / "control_distritos.parquet")
        dict_dir = staging_dir / "dict"
        dict_dir.mkdir(parents=True, exist_ok=True)
        pl.DataFrame(
            {
                "dataset_id": ["censo_2017"],
                "tabla": ["personas"],
                "nombre_variable": ["c5p2"],
                "valor_codigo": ["1"],
                "etiqueta_categoria": ["Hombre"],
                "es_valor_perdido": [False],
            }
        ).write_parquet(dict_dir / "codigos_variables.parquet")
        build_geographies(
            "censo_2017",
            carto_dir=carto_dir,
            output_dir=staging_dir / "geo",
            control_distritos=ctrl_df,
            require_complete_coverage=True,
        )

        vids = [f"{i+1:04d}" for i in range(n_viv)]
        viv_df = pl.DataFrame(
            {
                "ubigeo": ["180101"] * n_viv,
                "ccdd": ["18"] * n_viv,
                "id_vivienda": vids,
                "varea": ["1"] * n_viv,
                "c2p1": ["1"] * n_viv,
                "c2p2": ["1"] * n_viv,
                "c2p6": ["1" if i % 2 == 0 else "5" for i in range(n_viv)],
                "c2p12": [1 if i % 3 == 0 else 4 for i in range(n_viv)],
                "c2p13": ["3" if i % 2 == 0 else "1" for i in range(n_viv)],
            }
        )
        hog_df = pl.DataFrame(
            {
                "ubigeo": ["180101"] * n_viv,
                "ccdd": ["18"] * n_viv,
                "id_vivienda": vids,
                "id_hogar": ["1"] * n_viv,
                "hnrohog": ["1"] * n_viv,
            }
        )
        per_rows: list[dict[str, object]] = []
        for idx, vid in enumerate(vids):
            for pid in range(1, 4):
                age = 10 if pid == 1 else (30 if pid == 2 else 70)
                per_rows.append(
                    {
                        "ubigeo": "180101",
                        "ccdd": "18",
                        "id_vivienda": vid,
                        "id_hogar": "1",
                        "id_persona": str(pid),
                        "c5p2": "1",
                        "c5p41": age,
                        "c5p12": "2" if (age >= 15 and idx % 5 == 0) else "1",
                        "c5p14": "2" if (age == 10 and idx % 4 == 0) else "1",
                        "c5p97": "0" if idx % 6 == 0 else "1",
                    }
                )
        per_df = pl.DataFrame(per_rows)
        norm = ensure_composite_keys_and_geo_ids(
            {"viviendas": viv_df, "hogares": hog_df, "personas": per_df}
        )
        enriched = {t: apply_derived_columns(df, t, "censo_2017") for t, df in norm.items()}
        write_partitioned_microdata(enriched, staging_dir / "micro")
        build_aggregates(
            "censo_2017",
            staging_dir=staging_dir,
            ccdd_filter="18",
            control_distritos=ctrl_df,
        )

        release_dir = base_dir / "release" / "dr-sem-parity"
        publish_dataset_release(
            "censo_2017",
            release_id="dr-sem-parity",
            staging_dir=staging_dir,
            release_dir=release_dir,
            ccdd_filter="18",
        )
        loaded = load_release_to_clickhouse(
            "censo_2017",
            release_dir=release_dir,
            database=parity_db,
            host=host,
            port=port,
            user=etl_user,
            password=etl_pwd,
        )
        assert loaded.loaded_tables["metric_agregados"] > 0

        cat = load_catalog()
        ro_client: Any = clickhouse_connect.get_client(
            host=host, port=port, username=ro_user, password=ro_pwd, database=parity_db
        )
        duck_conn = duckdb.connect(":memory:")
        try:
            for tbl in ("viviendas", "hogares_flat", "personas_flat"):
                pq = (release_dir / "censo_2017" / "olap" / f"{tbl}.parquet").as_posix()
                duck_conn.execute(f"CREATE VIEW {tbl} AS SELECT * FROM read_parquet('{pq}')")

            metrics_to_check = [
                "viv_agua_red_publica",
                "viv_hacinamiento",
                "hog_propia_con_titulo",
                "hog_nbi4_inasistencia_escolar",
                "pob_analfabetismo_15mas",
                "pob_razon_dependencia_demografica",
                "pob_con_discapacidad",
            ]
            for m_id in metrics_to_check:
                ch_mic = execute_metric_clickhouse(
                    cat, ro_client, "censo_2017", m_id, GeoLevel.DEPARTAMENTO, mode="microdata"
                )
                ch_agg = execute_metric_clickhouse(
                    cat, ro_client, "censo_2017", m_id, GeoLevel.DEPARTAMENTO, mode="aggregated"
                )
                dk_mic = execute_metric_duckdb(
                    cat, duck_conn, "censo_2017", m_id, GeoLevel.DEPARTAMENTO, mode="microdata"
                )
                assert ch_mic.rows[0].num == pytest.approx(ch_agg.rows[0].num)
                assert ch_mic.rows[0].den == pytest.approx(ch_agg.rows[0].den)
                assert ch_mic.rows[0].value == pytest.approx(dk_mic.rows[0].value)
        finally:
            duck_conn.close()
    finally:
        admin_client.command(f"DROP DATABASE IF EXISTS {parity_db}")
