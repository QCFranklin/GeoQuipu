"""Fachada compatible de extracción REDATAM (CLI Open REDATAM, binarios `.dicX` y CSV)."""

from __future__ import annotations

from geoquipu_etl.extract.redatam_binary import extract_redatam_binary_partitions
from geoquipu_etl.extract.redatam_csv import extract_redatam_csv_dir
from geoquipu_etl.extract.redatam_labels import (
    build_codigos_variables_from_cats,
    build_codigos_variables_from_redatam_labels,
    run_open_redatam_cli,
)

__all__ = [
    "build_codigos_variables_from_cats",
    "build_codigos_variables_from_redatam_labels",
    "extract_redatam_binary_partitions",
    "extract_redatam_csv_dir",
    "run_open_redatam_cli",
]
