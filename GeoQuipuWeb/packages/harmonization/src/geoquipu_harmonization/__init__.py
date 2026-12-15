"""Motor de armonización espacial e intercensal de GeoQuipu (`SPEC-02`)."""

from geoquipu_harmonization.builder import (
    build_crosswalk_table,
    compose_crosswalks,
    normalize_lima_ubigeo,
    validate_crosswalk_invariants,
)
from geoquipu_harmonization.compare import (
    apply_crosswalk,
    decimal_year,
    exact_years_between,
)
from geoquipu_harmonization.models import (
    CROSSWALK_POLARS_SCHEMA,
    CrosswalkRow,
    CrosswalkTypeChange,
    HarmonizedComparisonRow,
    IntercensalComparisonResult,
)

__all__ = [
    "CROSSWALK_POLARS_SCHEMA",
    "CrosswalkRow",
    "CrosswalkTypeChange",
    "HarmonizedComparisonRow",
    "IntercensalComparisonResult",
    "apply_crosswalk",
    "build_crosswalk_table",
    "compose_crosswalks",
    "decimal_year",
    "exact_years_between",
    "normalize_lima_ubigeo",
    "validate_crosswalk_invariants",
]
