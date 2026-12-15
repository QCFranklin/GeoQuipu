"""Normalización de microdatos INEI: claves compuestas, derivadas `d_*`, agregados y cuadratura."""

from geoquipu_etl.transform.aggregates import (
    AggBuildResult,
    build_aggregates,
    build_metric_aggregates,
    build_metric_aggregates_from_cuadros,
)
from geoquipu_etl.transform.control_totals import (
    ControlMismatchError,
    ControlReconciliationReport,
    reconcile_district_count_frames,
    reconcile_microdata_with_control,
    write_partitioned_microdata,
)
from geoquipu_etl.transform.derived import (
    DerivedColumnSpec,
    DerivedDatasetSpec,
    apply_derived_columns,
    load_derived_rules,
)
from geoquipu_etl.transform.keys import (
    KEY_COLUMNS_BY_TABLE,
    ensure_composite_keys_and_geo_ids,
    validate_referential_integrity,
)

__all__ = [
    "KEY_COLUMNS_BY_TABLE",
    "AggBuildResult",
    "ControlMismatchError",
    "ControlReconciliationReport",
    "DerivedColumnSpec",
    "DerivedDatasetSpec",
    "apply_derived_columns",
    "build_aggregates",
    "build_metric_aggregates",
    "build_metric_aggregates_from_cuadros",
    "ensure_composite_keys_and_geo_ids",
    "load_derived_rules",
    "reconcile_district_count_frames",
    "reconcile_microdata_with_control",
    "validate_referential_integrity",
    "write_partitioned_microdata",
]
