"""Verificación bloqueante de calidad del release (`qa-release`) (`IMPL-01 §2.6`)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import clickhouse_connect
import polars as pl
from pydantic import BaseModel, Field

from geoquipu_core import get_settings
from geoquipu_etl.contracts import ContractValidationError
from geoquipu_etl.publish.manifest import ReleaseManifest, sha256_file
from geoquipu_etl.sources import load_control_distritos, load_control_totales


class QAReleaseReport(BaseModel):
    """Informe auditable de integridad SHA-256, cuadratura Parquet y ClickHouse (`readonly=1`)."""

    release_id: str
    dataset_id: str
    microdata_status: str
    verified_artifacts: int
    parquet_exact_match: bool
    clickhouse_checked: bool
    clickhouse_exact_match: bool | None = None
    expected_totals: dict[str, int] = Field(default_factory=dict)
    parquet_totals: dict[str, int] = Field(default_factory=dict)
    clickhouse_totals: dict[str, int] = Field(default_factory=dict)
    errors: list[str] = Field(default_factory=list)


def qa_release(
    dataset_id: str,
    *,
    release_dir: Path,
    ccdd_filter: str | None = None,
    check_clickhouse: bool = True,
    database: str | None = None,
    host: str | None = None,
    port: int | None = None,
    ro_user: str | None = None,
    ro_password: str | None = None,
    control_distritos: pl.DataFrame | None = None,
) -> QAReleaseReport:
    """Audita hashes, cuadratura Parquet y paridad en ClickHouse usando usuario `readonly=1`."""
    manifest_path = release_dir / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"No existe manifest.json en release: {manifest_path}")

    manifest = ReleaseManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    if dataset_id not in manifest.datasets:
        raise KeyError(f"Dataset '{dataset_id}' no publicado en {manifest_path}")

    ds_entry = manifest.datasets[dataset_id]
    errors: list[str] = []

    # 1. Verificación criptográfica SHA-256
    verified_count = 0
    for rel_path, artifact in ds_entry.artifacts.items():
        full_path = release_dir / rel_path
        if not full_path.is_file():
            errors.append(f"Artefacto faltante en release: {rel_path}")
            continue
        actual_hash = sha256_file(full_path)
        if actual_hash != artifact.sha256:
            errors.append(f"Hash SHA-256 divergente en {rel_path}")
            continue
        verified_count += 1

    # 2. Cuadratura exacta contra control oficial INEI (o inyectado en pruebas)
    ctrl_dist = (
        control_distritos
        if control_distritos is not None
        else load_control_distritos(dataset_id, ccdd_filter=ccdd_filter)
    )
    expected_totals = {
        "distritos": ctrl_dist.height,
        "viviendas_empadronadas": int(ctrl_dist["viviendas_empadronadas"].sum()),
        "hogares": int(ctrl_dist["hogares"].sum()),
        "pob_censada": int(ctrl_dist["poblacion_censada"].sum()),
    }

    if ccdd_filter is None and control_distritos is None:
        ctrl_tot = load_control_totales(dataset_id)
        per_row = ctrl_tot.filter(pl.col("codigo") == "PER").to_dicts()[0]
        if (
            int(per_row["viviendas_empadronadas"]) != expected_totals["viviendas_empadronadas"]
            or int(per_row["hogares"]) != expected_totals["hogares"]
            or int(per_row["poblacion_censada"]) != expected_totals["pob_censada"]
        ):
            errors.append("Desajuste interno entre control_distritos.csv y control_totales.csv")

    agg_dist = pl.read_parquet(release_dir / dataset_id / "agg" / "agregados_distrito.parquet")
    agg_pais = pl.read_parquet(release_dir / dataset_id / "agg" / "agregados_pais.parquet")
    pais_row = agg_pais.to_dicts()[0]
    parquet_totals = {
        "distritos": agg_dist.height,
        "viviendas_empadronadas": int(agg_dist["viviendas_empadronadas"].sum()),
        "hogares": int(agg_dist["hogares"].sum()),
        "pob_censada": int(agg_dist["pob_censada"].sum()),
    }
    parquet_exact_match = (
        parquet_totals == expected_totals
        and int(pais_row["pob_censada"]) == expected_totals["pob_censada"]
    )
    if not parquet_exact_match:
        errors.append(f"Cuadratura Parquet divergente: {parquet_totals} != {expected_totals}")

    # 3. Verificación ClickHouse con usuario readonly=1
    ch_exact: bool | None = None
    ch_totals: dict[str, int] = {}
    if check_clickhouse:
        settings = get_settings()
        db = database or settings.clickhouse_database
        ch_host = host or settings.clickhouse_host
        ch_port = port or settings.clickhouse_port
        ch_user = ro_user or os.environ.get("CLICKHOUSE_RO_USER", "").strip() or "geoquipu_ro"
        if ro_password is not None:
            ch_pwd = ro_password
        else:
            env_ro_pwd = os.environ.get("CLICKHOUSE_RO_PASSWORD", "").strip()
            if env_ro_pwd:
                ch_pwd = env_ro_pwd
            elif settings.clickhouse_user == ch_user and settings.clickhouse_password:
                ch_pwd = settings.clickhouse_password
            else:
                ch_pwd = "change_me_ro"
        client: Any = clickhouse_connect.get_client(
            host=ch_host,
            port=ch_port,
            username=ch_user,
            password=ch_pwd,
        )
        res = client.query(
            f"""
            SELECT
                count() AS distritos,
                toInt64(sum(viviendas_empadronadas)) AS viv,
                toInt64(sum(hogares)) AS hog,
                toInt64(sum(pob_censada)) AS pob
            FROM {db}.agregados_territoriales
            WHERE dataset_id = {{ds:String}} AND geo_level = 'distrito'
            """,
            parameters={"ds": dataset_id},
        )
        row = res.first_row
        ch_totals = {
            "distritos": int(row[0]),
            "viviendas_empadronadas": int(row[1]),
            "hogares": int(row[2]),
            "pob_censada": int(row[3]),
        }
        dict_probe = client.query(
            f"SELECT dictGet('{db}.dict_territorios', 'nombre', tuple({{ds:String}}, 'pais:PER'))",
            parameters={"ds": dataset_id},
        ).first_row
        if not dict_probe or not dict_probe[0]:
            errors.append(f"Diccionario {db}.dict_territorios sin entrada 'pais:PER'")

        if ds_entry.microdata_status == "complete":
            per_ch = client.query(
                f"SELECT count() FROM {db}.personas_flat WHERE dataset_id = {{ds:String}}",
                parameters={"ds": dataset_id},
            ).first_row
            if int(per_ch[0]) != expected_totals["pob_censada"]:
                errors.append(
                    f"ClickHouse personas_flat ({per_ch[0]}) != "
                    f"control ({expected_totals['pob_censada']})"
                )

        ch_exact = ch_totals == expected_totals
        if not ch_exact:
            errors.append(f"Cuadratura ClickHouse divergente: {ch_totals} != {expected_totals}")

    report = QAReleaseReport(
        release_id=manifest.release_id,
        dataset_id=dataset_id,
        microdata_status=ds_entry.microdata_status,
        verified_artifacts=verified_count,
        parquet_exact_match=parquet_exact_match,
        clickhouse_checked=check_clickhouse,
        clickhouse_exact_match=ch_exact,
        expected_totals=expected_totals,
        parquet_totals=parquet_totals,
        clickhouse_totals=ch_totals,
        errors=errors,
    )
    if errors:
        raise ContractValidationError("QA de release falló:\n- " + "\n- ".join(errors))
    return report
