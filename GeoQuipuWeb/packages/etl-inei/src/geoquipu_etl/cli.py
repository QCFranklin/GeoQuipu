"""Interfaz de línea de comandos del pipeline ETL INEI (`ARCH-02 §2`)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from geoquipu_core import get_settings
from geoquipu_etl.cli_stages_ingest import (
    find_redatam_dictionary as _find_redatam_dictionary,
)
from geoquipu_etl.cli_stages_ingest import (
    find_redatam_sources as _find_redatam_sources,
)
from geoquipu_etl.cli_stages_ingest import (
    run_extract as _run_extract,
)
from geoquipu_etl.cli_stages_ingest import (
    run_fetch as _run_fetch,
)
from geoquipu_etl.cli_stages_ingest import (
    run_transform as _run_transform,
)
from geoquipu_etl.cli_stages_publish import (
    run_build_agg as _run_build_agg,
)
from geoquipu_etl.cli_stages_publish import (
    run_build_geo as _run_build_geo,
)
from geoquipu_etl.cli_stages_publish import (
    run_build_tiles as _run_build_tiles,
)
from geoquipu_etl.cli_stages_publish import (
    run_build_weights as _run_build_weights,
)
from geoquipu_etl.cli_stages_publish import (
    run_full_pipeline as _run_full_pipeline,
)
from geoquipu_etl.cli_stages_publish import (
    run_harmonize as _run_harmonize,
)
from geoquipu_etl.cli_stages_publish import (
    run_load_olap as _run_load_olap,
)
from geoquipu_etl.cli_stages_publish import (
    run_publish as _run_publish,
)
from geoquipu_etl.cli_stages_publish import (
    run_qa_release as _run_qa_release,
)


def build_parser() -> argparse.ArgumentParser:
    """Construye el parser de subcomandos del pipeline ETL."""
    parser = argparse.ArgumentParser(
        prog="geoquipu-etl",
        description="Pipeline ETL oficial INEI de GeoQuipu",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("fetch", "Descarga y verifica SHA-256 de fuentes oficiales"),
        ("extract", "Extrae microdatos REDATAM/SPSS y `codigos_variables` a Parquet tipado"),
        ("transform", "Normaliza claves compuestas, columnas derivadas `d_*` y particiona micro"),
        ("build-geo", "Normaliza cartografía INEI y exporta GeoParquet + H3"),
        ("build-weights", "Calcula matrices Queen (.gal) con política de islas `knn1`"),
        ("harmonize", "Genera crosswalks intercensales y límites armonizados"),
        ("build-agg", "Materializa agregados oficiales por nivel geográfico"),
        ("build-tiles", "Genera PMTiles con Tippecanoe desde FlatGeobuf"),
        ("publish", "Publica release inmutable y manifest.json"),
        ("load-olap", "Carga agregados, tablas flat y diccionarios en ClickHouse"),
        ("qa-release", "Cuadra el release contra cifras oficiales INEI"),
        ("run", "Ejecuta el pipeline completo de Etapa 1 de forma idempotente"),
    ):
        cmd_parser = sub.add_parser(name, help=help_text)
        cmd_parser.add_argument("--dataset", required=True, help="Identificador de dataset_id")
        cmd_parser.add_argument(
            "--ccdd",
            default=None,
            help="Filtra un código de departamento de 2 dígitos (ej. 18 para Moquegua)",
        )
        if name == "fetch":
            cmd_parser.add_argument("--raw-dir", type=Path, default=None)
            cmd_parser.add_argument("--refresh", action="store_true")
        elif name == "extract":
            cmd_parser.add_argument("--raw-dir", type=Path, default=None)
            cmd_parser.add_argument("--staging-dir", type=Path, default=None)
        elif name == "transform":
            cmd_parser.add_argument("--staging-dir", type=Path, default=None)
            cmd_parser.add_argument("--no-strict-control", action="store_true")
        elif name == "build-geo":
            cmd_parser.add_argument("--carto-dir", type=Path, default=None)
            cmd_parser.add_argument("--staging-dir", type=Path, default=None)
            cmd_parser.add_argument("--require-complete-coverage", action="store_true")
        elif name == "build-weights":
            cmd_parser.add_argument("--staging-dir", type=Path, default=None)
            cmd_parser.add_argument("--island-policy", choices=("knn1", "none"), default="knn1")
        elif name == "harmonize":
            cmd_parser.add_argument(
                "--target-dataset",
                default="censo_2025",
                help="Identificador del dataset destino t2 (defecto: censo_2025)",
            )
            cmd_parser.add_argument(
                "--crosswalk-id",
                default="2017_2025",
                help="Identificador del crosswalk (defecto: 2017_2025)",
            )
            cmd_parser.add_argument("--staging-dir", type=Path, default=None)
            cmd_parser.add_argument("--release-dir", type=Path, default=None)
            cmd_parser.add_argument("--normas-csv", type=Path, default=None)
            cmd_parser.add_argument("--database", default=None)
            cmd_parser.add_argument("--skip-tiles", action="store_true")
            cmd_parser.add_argument("--skip-olap", action="store_true")
        elif name == "build-tiles":
            cmd_parser.add_argument("--staging-dir", type=Path, default=None)
        elif name == "build-agg":
            cmd_parser.add_argument("--raw-dir", type=Path, default=None)
            cmd_parser.add_argument("--staging-dir", type=Path, default=None)
        elif name == "publish":
            cmd_parser.add_argument("--release-id", default=None)
            cmd_parser.add_argument("--staging-dir", type=Path, default=None)
            cmd_parser.add_argument("--release-dir", type=Path, default=None)
        elif name == "load-olap":
            cmd_parser.add_argument("--release-dir", type=Path, default=None)
            cmd_parser.add_argument("--database", default=None)
        elif name == "qa-release":
            cmd_parser.add_argument("--release-dir", type=Path, default=None)
            cmd_parser.add_argument("--database", default=None)
            cmd_parser.add_argument("--skip-clickhouse", action="store_true")
        elif name == "run":
            cmd_parser.add_argument("--skip-olap", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada CLI del ETL."""
    parser = build_parser()
    args = parser.parse_args(argv)
    settings = get_settings()

    if args.command == "fetch":
        result = _run_fetch(
            args.dataset, ccdd=args.ccdd, raw_dir=args.raw_dir, refresh=args.refresh
        )
    elif args.command == "extract":
        result = _run_extract(
            args.dataset, ccdd=args.ccdd, raw_dir=args.raw_dir, staging_dir=args.staging_dir
        )
    elif args.command == "transform":
        result = _run_transform(
            args.dataset,
            ccdd=args.ccdd,
            staging_dir=args.staging_dir,
            strict_control=not args.no_strict_control,
        )
    elif args.command == "build-geo":
        result = _run_build_geo(
            args.dataset,
            ccdd=args.ccdd,
            carto_dir=args.carto_dir,
            staging_dir=args.staging_dir,
            require_complete_coverage=args.require_complete_coverage,
        )
    elif args.command == "build-weights":
        result = _run_build_weights(
            args.dataset, staging_dir=args.staging_dir, island_policy=args.island_policy
        )
    elif args.command == "build-tiles":
        result = _run_build_tiles(args.dataset, staging_dir=args.staging_dir)
    elif args.command == "build-agg":
        result = _run_build_agg(
            args.dataset, ccdd=args.ccdd, raw_dir=args.raw_dir, staging_dir=args.staging_dir
        )
    elif args.command == "publish":
        result = _run_publish(
            args.dataset,
            ccdd=args.ccdd,
            release_id=args.release_id,
            staging_dir=args.staging_dir,
            release_dir=args.release_dir,
        )
    elif args.command == "load-olap":
        result = _run_load_olap(
            args.dataset, release_dir=args.release_dir, database=args.database
        )
    elif args.command == "qa-release":
        result = _run_qa_release(
            args.dataset,
            ccdd=args.ccdd,
            release_dir=args.release_dir,
            check_clickhouse=not args.skip_clickhouse,
            database=args.database,
        )
    elif args.command == "harmonize":
        result = _run_harmonize(
            args.dataset,
            to_dataset_id=args.target_dataset,
            crosswalk_id=args.crosswalk_id,
            staging_dir=args.staging_dir,
            release_dir=args.release_dir,
            normas_csv=args.normas_csv,
            database=args.database,
            build_tiles=not args.skip_tiles,
            skip_olap=args.skip_olap,
        )
    elif args.command == "run":
        result = _run_full_pipeline(args.dataset, ccdd=args.ccdd, skip_olap=args.skip_olap)
    else:
        sys.stderr.write(
            f"[geoquipu-etl] Subcomando '{args.command}' para dataset '{args.dataset}' "
            f"(release={settings.geoquipu_data_release}) pendiente para hitos posteriores.\n"
        )
        return 1

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


__all__ = [
    "_find_redatam_dictionary",
    "_find_redatam_sources",
    "_run_build_agg",
    "_run_build_geo",
    "_run_build_tiles",
    "_run_build_weights",
    "_run_extract",
    "_run_fetch",
    "_run_full_pipeline",
    "_run_harmonize",
    "_run_load_olap",
    "_run_publish",
    "_run_qa_release",
    "_run_transform",
    "build_parser",
    "main",
]

if __name__ == "__main__":
    raise SystemExit(main())
