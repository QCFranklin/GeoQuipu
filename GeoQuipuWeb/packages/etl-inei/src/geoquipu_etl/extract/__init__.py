"""Extractores de fuentes INEI (`redatam`, `readstat`) y metadatos `codigos_variables`."""

from geoquipu_etl.extract.common import (
    DEFAULT_CODE_WIDTHS,
    classify_missing_category,
    force_string_code_columns,
    infer_universe_from_label,
    normalize_column_names,
    write_staging_parquet,
)
from geoquipu_etl.extract.readstat import (
    build_codigos_variables_from_readstat_meta,
    extract_readstat_file,
)
from geoquipu_etl.extract.redatam import (
    build_codigos_variables_from_cats,
    build_codigos_variables_from_redatam_labels,
    extract_redatam_binary_partitions,
    extract_redatam_csv_dir,
    run_open_redatam_cli,
)
from geoquipu_etl.extract.redatam_web import (
    RedatamWebClient,
    fetch_censo_2025_cuadros,
    parse_redatam_table_html,
)

__all__ = [
    "DEFAULT_CODE_WIDTHS",
    "RedatamWebClient",
    "build_codigos_variables_from_cats",
    "build_codigos_variables_from_readstat_meta",
    "build_codigos_variables_from_redatam_labels",
    "classify_missing_category",
    "extract_readstat_file",
    "extract_redatam_binary_partitions",
    "extract_redatam_csv_dir",
    "fetch_censo_2025_cuadros",
    "force_string_code_columns",
    "infer_universe_from_label",
    "normalize_column_names",
    "parse_redatam_table_html",
    "run_open_redatam_cli",
    "write_staging_parquet",
]
