"""CLI de validación y exportación de esquemas del catálogo semántico."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from geoquipu_semantic.loader import default_catalog_dir, load_catalog, load_variable_dictionaries
from geoquipu_semantic.schema.models import export_json_schemas
from geoquipu_semantic.validator import validate_catalog


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="geoquipu-catalog",
        description="Validador y utilidades del catálogo semántico de GeoQuipu.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    check_cmd = sub.add_parser("check", help="Valida YAML, AST SQL y diccionarios INEI.")
    check_cmd.add_argument(
        "--catalog-dir",
        type=Path,
        default=None,
        help="Ruta alternativa del catálogo semántico.",
    )
    check_cmd.add_argument(
        "--export-schemas",
        action="store_true",
        help="Regenera los archivos JSON Schema bajo <catalog>/schema/.",
    )
    check_cmd.add_argument(
        "--skip-dictionaries",
        action="store_true",
        help="Omite la verificación contra diccionarios REDATAM.",
    )

    args = parser.parse_args(argv)
    if args.command == "check":
        catalog_dir = args.catalog_dir or default_catalog_dir()
        if args.export_schemas:
            written = export_json_schemas(catalog_dir / "schema")
            print(f"[schema] Exportados {len(written)} archivos en {catalog_dir / 'schema'}")

        catalog = load_catalog(catalog_dir)
        dictionaries = (
            None if args.skip_dictionaries else load_variable_dictionaries(catalog_dir)
        )
        errors = validate_catalog(
            catalog,
            dictionaries=dictionaries,
            check_dictionaries=not args.skip_dictionaries,
        )
        if errors:
            print(f"ERROR: Catálogo semántico inválido ({len(errors)} errores):", file=sys.stderr)
            for err in errors:
                print(f"  - {err}", file=sys.stderr)
            return 1

        print(
            "OK: Catálogo semántico válido "
            f"({len(catalog.censuses)} censos, "
            f"{len(catalog.metrics)} métricas, "
            f"{len(catalog.notes)} notas, "
            f"{len(catalog.metric_crosswalks)} crosswalks)."
        )
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
