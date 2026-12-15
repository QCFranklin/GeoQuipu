"""Publicación inmutable de `data/release/<release_id>/` y `manifest.json` (`CONV-00 §4`)."""

from __future__ import annotations

import hashlib
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import polars as pl
from pydantic import BaseModel, Field

from geoquipu_etl.contracts import ContractValidationError
from geoquipu_etl.publish.flat_projections import (
    DERIVED_PER_COLS,
    DERIVED_VIV_COLS,
    build_flat_projections,
)


class ArtifactEntry(BaseModel):
    """Registro verificable de un artefacto dentro del release inmutable."""

    relative_path: str
    sha256: str
    bytes: int
    rows: int | None = None


class DatasetReleaseEntry(BaseModel):
    """Estado, totales y artefactos publicados para un `dataset_id`."""

    dataset_id: str
    microdata_status: Literal["complete", "pending_offline_bundle"]
    ccdd_filter: str | None = None
    totals: dict[str, int] = Field(default_factory=dict)
    artifacts: dict[str, ArtifactEntry] = Field(default_factory=dict)


class ReleaseManifest(BaseModel):
    """Manifiesto canónico del release (`data/release/<release_id>/manifest.json`)."""

    schema_version: str = "1.0.0"
    min_api_version: str = "0.1.0"
    release_id: str
    created_at_utc: str
    datasets: dict[str, DatasetReleaseEntry] = Field(default_factory=dict)


def sha256_file(path: Path) -> str:
    """Calcula hash SHA-256 en streaming para cualquier artefacto."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _parquet_row_count(path: Path) -> int | None:
    if path.suffix.lower() not in {".parquet", ".geoparquet"}:
        return None
    try:
        return int(pl.scan_parquet(path).select(pl.len()).collect().item())
    except Exception:
        return None


def _copy_and_record(
    src: Path,
    dst: Path,
    *,
    release_dir: Path,
    artifacts: dict[str, ArtifactEntry],
) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    rel = dst.relative_to(release_dir).as_posix()
    artifacts[rel] = ArtifactEntry(
        relative_path=rel,
        sha256=sha256_file(dst),
        bytes=dst.stat().st_size,
        rows=_parquet_row_count(dst),
    )


def publish_dataset_release(
    dataset_id: str,
    *,
    release_id: str,
    staging_dir: Path,
    release_dir: Path,
    ccdd_filter: str | None = None,
) -> ReleaseManifest:
    """Publica artefactos de `staging/<dataset_id>/` en `release/<release_id>/manifest.json`."""
    if not staging_dir.is_dir():
        raise FileNotFoundError(
            f"No existe directorio de staging para '{dataset_id}': {staging_dir}"
        )

    release_dir.mkdir(parents=True, exist_ok=True)
    ds_release = release_dir / dataset_id
    artifacts: dict[str, ArtifactEntry] = {}

    agg_dir = staging_dir / "agg"
    agg_files = sorted(agg_dir.glob("agregados_*.parquet")) if agg_dir.is_dir() else []
    survey_est_src = agg_dir / "survey_estimates.parquet"
    if not agg_files and not survey_est_src.is_file():
        raise ContractValidationError(
            f"Faltan agregados o estimados de encuesta en {agg_dir}. "
            f"Ejecuta primero `build-agg --dataset {dataset_id}`."
        )
    for src in agg_files:
        _copy_and_record(
            src, ds_release / "agg" / src.name, release_dir=release_dir, artifacts=artifacts
        )
    if survey_est_src.is_file():
        _copy_and_record(
            survey_est_src,
            ds_release / "agg" / survey_est_src.name,
            release_dir=release_dir,
            artifacts=artifacts,
        )

    geo_pq = staging_dir / "geo" / "unidades_geograficas.geoparquet"
    geo_dict = staging_dir / "geo" / "diccionario_geografico.parquet"
    if geo_pq.is_file():
        _copy_and_record(
            geo_pq,
            ds_release / "geo" / geo_pq.name,
            release_dir=release_dir,
            artifacts=artifacts,
        )
    if geo_dict.is_file():
        _copy_and_record(
            geo_dict,
            ds_release / "dict" / geo_dict.name,
            release_dir=release_dir,
            artifacts=artifacts,
        )

    cod_vars = staging_dir / "dict" / "codigos_variables.parquet"
    if cod_vars.is_file():
        _copy_and_record(
            cod_vars,
            ds_release / "dict" / cod_vars.name,
            release_dir=release_dir,
            artifacts=artifacts,
        )

    weights_dir = staging_dir / "weights"
    if weights_dir.is_dir():
        for src in sorted(weights_dir.glob("*")):
            if src.is_file():
                _copy_and_record(
                    src,
                    ds_release / "weights" / src.name,
                    release_dir=release_dir,
                    artifacts=artifacts,
                )

    pmtiles = staging_dir / "tiles" / f"{dataset_id}.pmtiles"
    if pmtiles.is_file():
        _copy_and_record(
            pmtiles,
            release_dir / "tiles" / pmtiles.name,
            release_dir=release_dir,
            artifacts=artifacts,
        )

    web_dir = staging_dir / "web"
    if web_dir.is_dir():
        for src in sorted(web_dir.glob("*.parquet")):
            _copy_and_record(
                src,
                release_dir / "web" / src.name,
                release_dir=release_dir,
                artifacts=artifacts,
            )

    micro_dir = staging_dir / "micro"
    olap_dir = staging_dir / "olap"
    flat_paths = build_flat_projections(
        micro_dir, olap_dir, dataset_id=dataset_id, ccdd_filter=ccdd_filter
    )
    if flat_paths:
        microdata_status: Literal["complete", "pending_offline_bundle"] = "complete"
        for src in sorted(micro_dir.glob("*/ccdd=*/*.parquet")):
            rel_sub = src.relative_to(micro_dir)
            _copy_and_record(
                src,
                ds_release / "micro" / rel_sub,
                release_dir=release_dir,
                artifacts=artifacts,
            )
        for src in flat_paths.values():
            _copy_and_record(
                src,
                ds_release / "olap" / src.name,
                release_dir=release_dir,
                artifacts=artifacts,
            )
        from geoquipu_etl.transform.aggregates import build_metric_aggregates

        metric_agg_path = build_metric_aggregates(
            dataset_id,
            olap_dir=olap_dir,
            agg_dir=agg_dir,
            source_mode="microdata",
        )
        if metric_agg_path is not None and metric_agg_path.is_file():
            _copy_and_record(
                metric_agg_path,
                ds_release / "agg" / metric_agg_path.name,
                release_dir=release_dir,
                artifacts=artifacts,
            )
    elif survey_est_src.is_file():
        microdata_status = "complete"
    else:
        microdata_status = "pending_offline_bundle"
        existing_metric_agg = agg_dir / "metric_agregados.parquet"
        if existing_metric_agg.is_file():
            _copy_and_record(
                existing_metric_agg,
                ds_release / "agg" / existing_metric_agg.name,
                release_dir=release_dir,
                artifacts=artifacts,
            )

    pais_file = ds_release / "agg" / "agregados_pais.parquet"
    if pais_file.is_file():
        pais_agg = pl.read_parquet(pais_file).to_dicts()[0]
        totals = {
            "viviendas_empadronadas": int(pais_agg["viviendas_empadronadas"]),
            "hogares": int(pais_agg["hogares"]),
            "pob_censada": int(pais_agg["pob_censada"]),
        }
    elif survey_est_src.is_file():
        s_df = pl.read_parquet(survey_est_src)
        totals = {
            "survey_metrics": int(s_df.select("metric_id").n_unique()),
            "survey_rows": int(s_df.height),
        }
    else:
        totals = {}

    manifest_path = release_dir / "manifest.json"
    if manifest_path.is_file():
        manifest = ReleaseManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    else:
        manifest = ReleaseManifest(
            release_id=release_id,
            created_at_utc=datetime.now(UTC).isoformat(),
        )

    manifest.created_at_utc = datetime.now(UTC).isoformat()
    manifest.datasets[dataset_id] = DatasetReleaseEntry(
        dataset_id=dataset_id,
        microdata_status=microdata_status,
        ccdd_filter=ccdd_filter,
        totals=totals,
        artifacts=artifacts,
    )
    manifest_path.write_text(
        json.dumps(manifest.model_dump(mode="json"), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return manifest


__all__ = [
    "DERIVED_PER_COLS",
    "DERIVED_VIV_COLS",
    "ArtifactEntry",
    "DatasetReleaseEntry",
    "ReleaseManifest",
    "build_flat_projections",
    "publish_dataset_release",
    "sha256_file",
]
