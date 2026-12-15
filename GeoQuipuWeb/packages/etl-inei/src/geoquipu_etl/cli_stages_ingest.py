"""Etapas de ingesta y transformación del pipeline ETL (`fetch`, `extract`, `transform`)."""

from __future__ import annotations

import gc
from pathlib import Path
from typing import Any

import polars as pl

from geoquipu_core import get_settings
from geoquipu_etl.contracts import CONTROL_DISTRITOS_SCHEMA, validate_contract
from geoquipu_etl.extract import (
    build_codigos_variables_from_cats,
    build_codigos_variables_from_redatam_labels,
    extract_readstat_file,
    extract_redatam_binary_partitions,
    extract_redatam_csv_dir,
    fetch_censo_2025_cuadros,
    run_open_redatam_cli,
    write_staging_parquet,
)
from geoquipu_etl.sources import load_control_distritos, load_source_spec
from geoquipu_etl.transform import (
    apply_derived_columns,
    ensure_composite_keys_and_geo_ids,
    reconcile_district_count_frames,
    reconcile_microdata_with_control,
    write_partitioned_microdata,
)


def find_redatam_sources(base_raw: Path) -> tuple[Path | None, Path | None]:
    """Busca `(dicx_path, dic_path)` en un directorio que contenga `.ptr`/`.rx`/`.rbf`."""
    if not base_raw.is_dir():
        return (None, None)
    candidate_dirs = [base_raw]
    for sub in sorted(base_raw.rglob("*")):
        if not sub.is_dir():
            continue
        if any(part.lower() in {"csv", "docs", "__pycache__"} for part in sub.parts):
            continue
        candidate_dirs.append(sub)

    for folder in candidate_dirs:
        files = [f for f in sorted(folder.iterdir()) if f.is_file()]
        has_binary_data = any(f.suffix.lower() in {".ptr", ".rx", ".rbf"} for f in files)
        if not has_binary_data:
            continue
        dic_plain = next((f for f in files if f.suffix.lower() == ".dic"), None)
        dic_xml = next((f for f in files if f.suffix.lower() == ".dicx"), None)
        if dic_plain is not None or dic_xml is not None:
            return (dic_xml, dic_plain)
    return (None, None)


def find_redatam_dictionary(base_raw: Path) -> Path | None:
    """Devuelve el diccionario principal `.dic` (o `.dicX`) junto a `.ptr`/`.rx`/`.rbf`."""
    dic_xml, dic_plain = find_redatam_sources(base_raw)
    return dic_plain or dic_xml


def run_fetch(
    dataset_id: str,
    *,
    ccdd: str | None = None,
    raw_dir: Path | None = None,
    refresh: bool = False,
) -> dict[str, Any]:
    """Ejecuta descarga de fuentes oficiales automatizables (`canal_alternativo: cuadros`)."""
    settings = get_settings()
    spec = load_source_spec(dataset_id)
    base_raw = raw_dir or (settings.geoquipu_data_dir / "raw" / dataset_id)
    if dataset_id == "censo_2025" and spec.canal_alternativo == "cuadros":
        return fetch_censo_2025_cuadros(
            base_raw / "cuadros",
            ccdd_filter=ccdd,
            refresh=refresh,
        )
    return {
        "dataset_id": dataset_id,
        "status": "manual_download_required",
        "canal": spec.canal,
        "canal_alternativo": spec.canal_alternativo,
        "url": spec.url,
    }


def run_extract(
    dataset_id: str,
    *,
    ccdd: str | None = None,
    raw_dir: Path | None = None,
    staging_dir: Path | None = None,
) -> dict[str, Any]:
    """Ejecuta `IMPL-01 §2.2`: extracción tipada, diccionario `codigos_variables` y contratos."""
    settings = get_settings()
    spec = load_source_spec(dataset_id)

    base_raw = raw_dir or (settings.geoquipu_data_dir / "raw" / dataset_id)
    base_staging = staging_dir or (settings.geoquipu_data_dir / "staging" / dataset_id)

    summary: dict[str, Any] = {
        "dataset_id": dataset_id,
        "canal": spec.canal,
        "ccdd": ccdd,
        "artifacts": [],
    }

    try:
        ctrl_df = load_control_distritos(dataset_id, ccdd_filter=ccdd)
        ctrl_df = validate_contract(
            ctrl_df, CONTROL_DISTRITOS_SCHEMA, label=f"control_distritos ({dataset_id})"
        )
        ctrl_out = write_staging_parquet(ctrl_df, base_staging / "control_distritos.parquet")
        summary["control_distritos_rows"] = ctrl_df.height
        summary["artifacts"].append(str(ctrl_out))
    except FileNotFoundError:
        pass

    cats_files = sorted(base_raw.glob("cats_*.json")) if base_raw.is_dir() else []
    if cats_files:
        codigos_df = build_codigos_variables_from_cats(dataset_id, cats_files[0])
        codigos_out = write_staging_parquet(
            codigos_df, base_staging / "dict" / "codigos_variables.parquet"
        )
        summary["codigos_variables_rows"] = codigos_df.height
        summary["artifacts"].append(str(codigos_out))

    csv_dir = base_raw / "csv"
    dic_xml, dic_plain = find_redatam_sources(base_raw)
    sav_files = (
        sorted(
            list(base_raw.glob("*.sav"))
            + list(base_raw.glob("*.zsav"))
            + list(base_raw.glob("*.dta"))
        )
        if base_raw.is_dir()
        else []
    )

    if dic_xml is not None:
        bin_res = extract_redatam_binary_partitions(
            dic_xml,
            base_staging / "micro",
            dataset_id=dataset_id,
            ccdd_filter=ccdd,
            encoding=spec.encoding,
        )
        for tabla, n_rows in bin_res["counts"].items():
            summary[f"micro_{tabla}_rows"] = n_rows
        summary["artifacts"].extend(bin_res["artifacts"])
    elif dic_plain is not None:
        exported_dir = base_staging / "raw_csv"
        run_open_redatam_cli(dic_plain, exported_dir)
        if not cats_files and (exported_dir / "Labels").is_dir():
            lbl_df = build_codigos_variables_from_redatam_labels(
                dataset_id, exported_dir / "Labels"
            )
            lbl_out = write_staging_parquet(
                lbl_df, base_staging / "dict" / "codigos_variables.parquet"
            )
            summary["codigos_variables_rows"] = lbl_df.height
            summary["artifacts"].append(str(lbl_out))
        extracted = extract_redatam_csv_dir(
            exported_dir, dataset_id, encoding=spec.encoding, ccdd_filter=ccdd
        )
        for tabla, df in extracted.items():
            out_path = write_staging_parquet(df, base_staging / "micro" / f"{tabla}.parquet")
            summary[f"micro_{tabla}_rows"] = df.height
            summary["artifacts"].append(str(out_path))
    elif csv_dir.is_dir():
        if not cats_files and (csv_dir / "Labels").is_dir():
            lbl_df = build_codigos_variables_from_redatam_labels(dataset_id, csv_dir / "Labels")
            lbl_out = write_staging_parquet(
                lbl_df, base_staging / "dict" / "codigos_variables.parquet"
            )
            summary["codigos_variables_rows"] = lbl_df.height
            summary["artifacts"].append(str(lbl_out))
        extracted = extract_redatam_csv_dir(
            csv_dir, dataset_id, encoding=spec.encoding, ccdd_filter=ccdd
        )
        for tabla, df in extracted.items():
            out_path = write_staging_parquet(df, base_staging / "micro" / f"{tabla}.parquet")
            summary[f"micro_{tabla}_rows"] = df.height
            summary["artifacts"].append(str(out_path))
    elif sav_files:
        for sav_path in sav_files:
            stem = sav_path.stem.lower()
            tabla = next(
                (t for t in ("viviendas", "hogares", "personas") if t[:-1] in stem),
                "personas",
            )
            df, cod_df = extract_readstat_file(
                sav_path,
                dataset_id=dataset_id,
                tabla=tabla,
                encoding=spec.encoding,
                ccdd_filter=ccdd,
            )
            out_path = write_staging_parquet(
                df, base_staging / "micro" / f"{sav_path.stem}.parquet"
            )
            summary[f"micro_{sav_path.stem}_rows"] = df.height
            summary["artifacts"].append(str(out_path))
            if not cats_files:
                cod_out = write_staging_parquet(
                    cod_df, base_staging / "dict" / f"{sav_path.stem}_codigos.parquet"
                )
                summary["artifacts"].append(str(cod_out))
    else:
        summary["microdata_status"] = "pending_offline_bundle"

    return summary


def run_transform(
    dataset_id: str,
    *,
    ccdd: str | None = None,
    staging_dir: Path | None = None,
    strict_control: bool = True,
) -> dict[str, Any]:
    """Ejecuta `IMPL-01 §2.3`: claves compuestas, `d_*` derivadas, cuadratura y partición."""
    settings = get_settings()
    load_source_spec(dataset_id)
    base_staging = staging_dir or (settings.geoquipu_data_dir / "staging" / dataset_id)
    micro_dir = base_staging / "micro"

    ctrl_parquet = base_staging / "control_distritos.parquet"
    ctrl_df = (
        pl.read_parquet(ctrl_parquet)
        if ctrl_parquet.is_file()
        else load_control_distritos(dataset_id, ccdd_filter=ccdd)
    )

    raw_tables: dict[str, pl.DataFrame] = {}
    for tabla in ("viviendas", "hogares", "personas"):
        flat_file = micro_dir / f"{tabla}.parquet"
        if flat_file.is_file():
            df = pl.read_parquet(flat_file)
            if ccdd is not None and "ccdd" in df.columns:
                df = df.filter(pl.col("ccdd") == ccdd)
            raw_tables[tabla] = df

    if raw_tables:
        normalized = ensure_composite_keys_and_geo_ids(raw_tables)
        enriched = {
            tabla: apply_derived_columns(df, tabla, dataset_id)
            for tabla, df in normalized.items()
        }
        report = reconcile_microdata_with_control(
            enriched,
            ctrl_df,
            dataset_id=dataset_id,
            ccdd_filter=ccdd,
            strict=strict_control,
        )
        written = write_partitioned_microdata(enriched, micro_dir)
        return {
            "dataset_id": dataset_id,
            "ccdd": ccdd,
            "status": "ok",
            "control_report": report.model_dump(mode="json"),
            "partitions": {t: [str(p) for p in paths] for t, paths in written.items()},
        }

    part_ccdds = sorted(
        {
            p.name.split("=", 1)[1]
            for tabla in ("viviendas", "hogares", "personas")
            for p in (micro_dir / tabla).glob("ccdd=*")
            if p.is_dir() and "=" in p.name
        }
    )
    if ccdd is not None:
        part_ccdds = [code for code in part_ccdds if code == ccdd]

    if not part_ccdds:
        return {
            "dataset_id": dataset_id,
            "ccdd": ccdd,
            "status": "pending_extracted_microdata",
            "partitions": {},
        }

    viv_cnt_parts: list[pl.DataFrame] = []
    hog_cnt_parts: list[pl.DataFrame] = []
    per_cnt_parts: list[pl.DataFrame] = []
    written_all: dict[str, list[str]] = {"viviendas": [], "hogares": [], "personas": []}

    for part_ccdd in part_ccdds:
        part_raw: dict[str, pl.DataFrame] = {}
        for tabla in ("viviendas", "hogares", "personas"):
            part_files = sorted((micro_dir / tabla / f"ccdd={part_ccdd}").glob("part-*.parquet"))
            if part_files:
                df_part = (
                    pl.read_parquet(part_files[0])
                    if len(part_files) == 1
                    else pl.concat([pl.read_parquet(fp) for fp in part_files])
                )
                part_raw[tabla] = df_part

        if not part_raw:
            continue

        normalized = ensure_composite_keys_and_geo_ids(part_raw)
        enriched = {
            tabla: apply_derived_columns(df, tabla, dataset_id)
            for tabla, df in normalized.items()
        }
        if "viviendas" in enriched:
            viv_cnt_parts.append(
                enriched["viviendas"]
                .group_by("ubigeo")
                .agg(pl.len().cast(pl.Int64).alias("viviendas_actual"))
            )
        if "hogares" in enriched:
            hog_cnt_parts.append(
                enriched["hogares"]
                .group_by("ubigeo")
                .agg(pl.len().cast(pl.Int64).alias("hogares_actual"))
            )
        if "personas" in enriched:
            per_cnt_parts.append(
                enriched["personas"]
                .group_by("ubigeo")
                .agg(pl.len().cast(pl.Int64).alias("personas_actual"))
            )

        written_part = write_partitioned_microdata(enriched, micro_dir)
        for tabla, paths in written_part.items():
            written_all[tabla].extend(str(p) for p in paths)

        del part_raw, normalized, enriched
        gc.collect()

    def _agg_counts(parts: list[pl.DataFrame], count_col: str) -> pl.DataFrame:
        if not parts:
            return pl.DataFrame(schema={"ubigeo": pl.String, count_col: pl.Int64})
        return pl.concat(parts).group_by("ubigeo").agg(pl.col(count_col).sum())

    report = reconcile_district_count_frames(
        viv_cnt=_agg_counts(viv_cnt_parts, "viviendas_actual"),
        hog_cnt=_agg_counts(hog_cnt_parts, "hogares_actual"),
        per_cnt=_agg_counts(per_cnt_parts, "personas_actual"),
        control_distritos_df=ctrl_df,
        dataset_id=dataset_id,
        ccdd_filter=ccdd,
        strict=strict_control,
    )
    return {
        "dataset_id": dataset_id,
        "ccdd": ccdd,
        "status": "ok",
        "control_report": report.model_dump(mode="json"),
        "partitions": {t: paths for t, paths in written_all.items() if paths},
    }
