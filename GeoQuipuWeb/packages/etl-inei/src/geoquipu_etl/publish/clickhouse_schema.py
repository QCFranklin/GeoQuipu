"""Esquema OLAP ClickHouse (`MergeTree ZSTD` + Dictionaries `COMPLEX_KEY_HASHED`)."""

from __future__ import annotations

from typing import Any


def ensure_database_and_schema(
    client: Any,
    *,
    db: str,
    dict_user: str,
    dict_password: str,
) -> None:
    """Crea idempotentemente base de datos, tablas OLAP y diccionarios en ClickHouse."""
    client.command(f"CREATE DATABASE IF NOT EXISTS {db}")

    client.command(
        f"""
        CREATE TABLE IF NOT EXISTS {db}.unidades_geograficas_meta (
            dataset_id String,
            geo_id String,
            parent_geo_id Nullable(String),
            geo_level String,
            codigo String,
            ubigeo Nullable(String),
            cod_dpto Nullable(String),
            cod_prov Nullable(String),
            nombre String,
            nombre_busqueda String,
            nombre_dpto Nullable(String),
            nombre_prov Nullable(String),
            nombre_dist Nullable(String),
            area String,
            region_natural String,
            lon Float64,
            lat Float64,
            area_km2 Float64,
            h3_r6 String,
            h3_r7 String,
            h3_r8 String,
            h3_r9 String
        )
        ENGINE = MergeTree()
        PARTITION BY dataset_id
        ORDER BY (dataset_id, geo_level, geo_id)
        SETTINGS index_granularity = 8192
        """
    )

    client.command(
        f"""
        CREATE TABLE IF NOT EXISTS {db}.codigos_variables (
            dataset_id String,
            tabla String,
            capitulo_inei String,
            nombre_variable String,
            descripcion_variable String,
            valor_codigo String,
            etiqueta_categoria String,
            universo_aplicacion String,
            es_valor_perdido Bool
        )
        ENGINE = MergeTree()
        PARTITION BY dataset_id
        ORDER BY (dataset_id, tabla, nombre_variable, valor_codigo)
        SETTINGS index_granularity = 8192
        """
    )

    client.command(
        f"""
        CREATE TABLE IF NOT EXISTS {db}.agregados_territoriales (
            dataset_id String,
            geo_id String,
            parent_geo_id Nullable(String),
            geo_level String,
            codigo String,
            nombre String,
            viviendas_empadronadas Int64,
            hogares Int64,
            pob_censada Int64,
            num_viviendas_empadronadas Int64,
            den_viviendas_empadronadas Int64,
            num_hogares Int64,
            den_hogares Int64,
            num_pob_censada Int64,
            den_pob_censada Int64,
            source_mode String
        )
        ENGINE = MergeTree()
        PARTITION BY dataset_id
        ORDER BY (dataset_id, geo_level, geo_id)
        SETTINGS index_granularity = 8192
        """
    )

    client.command(
        f"""
        CREATE TABLE IF NOT EXISTS {db}.metric_agregados (
            dataset_id String,
            metric_id String,
            geo_level String,
            geo_id String,
            parent_geo_id Nullable(String),
            num Float64,
            den Float64,
            n_excluded Int64 DEFAULT 0,
            source_mode String DEFAULT 'microdata'
        )
        ENGINE = MergeTree()
        PARTITION BY dataset_id
        ORDER BY (dataset_id, metric_id, geo_level, geo_id)
        SETTINGS index_granularity = 8192
        """
    )

    client.command(
        f"""
        CREATE TABLE IF NOT EXISTS {db}.survey_estimates (
            dataset_id String,
            metric_id String,
            geo_level String,
            geo_id String,
            parent_geo_id Nullable(String),
            nombre Nullable(String),
            estimate Nullable(Float64),
            display_estimate Nullable(Float64),
            se Nullable(Float64),
            ci_low Nullable(Float64),
            ci_high Nullable(Float64),
            cv_pct Nullable(Float64),
            deff Nullable(Float64),
            df Nullable(Int64),
            n_unweighted Int64,
            n_weighted Nullable(Float64),
            suppressed Bool,
            quality_flags String,
            source_module String
        )
        ENGINE = MergeTree()
        PARTITION BY dataset_id
        ORDER BY (dataset_id, metric_id, geo_level, geo_id)
        SETTINGS index_granularity = 8192
        """
    )

    client.command(
        f"""
        CREATE TABLE IF NOT EXISTS {db}.ubigeo_crosswalk (
            crosswalk_id String,
            source_dataset_id String,
            source_geo_id String,
            target_dataset_id String,
            target_geo_id String,
            harmonized_geo_id String,
            peso_area Float64,
            peso_poblacional Float64,
            tipo_cambio String,
            norma_legal Nullable(String),
            revisado_por String
        )
        ENGINE = MergeTree()
        PARTITION BY crosswalk_id
        ORDER BY (crosswalk_id, source_dataset_id, source_geo_id, target_geo_id)
        SETTINGS index_granularity = 8192
        """
    )

    client.command(
        f"""
        CREATE TABLE IF NOT EXISTS {db}.viviendas (
            dataset_id String,
            ubigeo String,
            ccdd String,
            cod_dpto String,
            cod_prov String,
            geo_id String,
            id_vivienda String,
            d_area String DEFAULT 'desconocido',
            d_es_vivienda_particular Bool DEFAULT false,
            d_es_vivienda_ocupada_presentes Bool DEFAULT false,
            n_personas Int32 DEFAULT 0,
            attrs_json String DEFAULT '{{}}'
        )
        ENGINE = MergeTree()
        PARTITION BY dataset_id
        ORDER BY (dataset_id, ubigeo, id_vivienda)
        SETTINGS index_granularity = 8192
        """
    )
    client.command(
        f"""
        ALTER TABLE {db}.viviendas
        ADD COLUMN IF NOT EXISTS n_personas Int32 DEFAULT 0 AFTER d_es_vivienda_ocupada_presentes
        """
    )

    client.command(
        f"""
        CREATE TABLE IF NOT EXISTS {db}.hogares_flat (
            dataset_id String,
            ubigeo String,
            ccdd String,
            cod_dpto String,
            cod_prov String,
            geo_id String,
            id_vivienda String,
            id_hogar String,
            d_area String DEFAULT 'desconocido',
            d_es_vivienda_particular Bool DEFAULT false,
            d_es_vivienda_ocupada_presentes Bool DEFAULT false,
            n_ninos_6_12_no_asisten Int32 DEFAULT 0,
            attrs_json String DEFAULT '{{}}'
        )
        ENGINE = MergeTree()
        PARTITION BY dataset_id
        ORDER BY (dataset_id, ubigeo, id_vivienda, id_hogar)
        SETTINGS index_granularity = 8192
        """
    )
    client.command(
        f"""
        ALTER TABLE {db}.hogares_flat
        ADD COLUMN IF NOT EXISTS n_ninos_6_12_no_asisten Int32 DEFAULT 0
        AFTER d_es_vivienda_ocupada_presentes
        """
    )

    client.command(
        f"""
        CREATE TABLE IF NOT EXISTS {db}.personas_flat (
            dataset_id String,
            ubigeo String,
            ccdd String,
            cod_dpto String,
            cod_prov String,
            geo_id String,
            id_vivienda String,
            id_hogar String,
            id_persona String,
            d_area String DEFAULT 'desconocido',
            d_es_vivienda_particular Bool DEFAULT false,
            d_es_vivienda_ocupada_presentes Bool DEFAULT false,
            d_sexo String DEFAULT 'desconocido',
            d_grupo_quinquenal String DEFAULT 'desconocido',
            d_grupo_edad_funcional String DEFAULT 'desconocido',
            d_mayor_15 Bool DEFAULT false,
            d_es_alfabeta_15m Nullable(Bool),
            attrs_json String DEFAULT '{{}}'
        )
        ENGINE = MergeTree()
        PARTITION BY dataset_id
        ORDER BY (dataset_id, ubigeo, id_vivienda, id_hogar, id_persona)
        SETTINGS index_granularity = 8192
        """
    )

    safe_user = dict_user.replace("'", "\\'")
    safe_pwd = dict_password.replace("'", "\\'")

    client.command(
        f"""
        CREATE OR REPLACE DICTIONARY {db}.dict_territorios (
            dataset_id String,
            geo_id String,
            geo_level String,
            codigo String,
            nombre String,
            nombre_busqueda String,
            region_natural String,
            area_km2 Float64
        )
        PRIMARY KEY dataset_id, geo_id
        SOURCE(CLICKHOUSE(
            HOST '127.0.0.1'
            PORT 9000
            USER '{safe_user}'
            PASSWORD '{safe_pwd}'
            DB '{db}'
            TABLE 'unidades_geograficas_meta'
        ))
        LIFETIME(MIN 0 MAX 0)
        LAYOUT(COMPLEX_KEY_HASHED())
        """
    )

    client.command(
        f"""
        CREATE OR REPLACE DICTIONARY {db}.dict_codigos_variables (
            dataset_id String,
            tabla String,
            nombre_variable String,
            valor_codigo String,
            etiqueta_categoria String,
            es_valor_perdido Bool
        )
        PRIMARY KEY dataset_id, tabla, nombre_variable, valor_codigo
        SOURCE(CLICKHOUSE(
            HOST '127.0.0.1'
            PORT 9000
            USER '{safe_user}'
            PASSWORD '{safe_pwd}'
            DB '{db}'
            TABLE 'codigos_variables'
        ))
        LIFETIME(MIN 0 MAX 0)
        LAYOUT(COMPLEX_KEY_HASHED())
        """
    )
