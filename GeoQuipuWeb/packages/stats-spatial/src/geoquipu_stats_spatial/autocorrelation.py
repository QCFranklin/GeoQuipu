"""Fachada compatible de autocorrelación espacial (Moran global y LISA + FDR) [SPEC-04 §2]."""

from __future__ import annotations

from geoquipu_stats_spatial._spatial_prep import MIN_SPATIAL_UNITS, ClusterLabel, SpatialInput
from geoquipu_stats_spatial.lisa import LisaParams, LisaResult, LisaSummary, LisaUnitRow, lisa_local
from geoquipu_stats_spatial.moran import (
    MoranGlobalParams,
    MoranGlobalResult,
    MoranGlobalSummary,
    MoranScatterPoint,
    moran_global,
)

__all__ = [
    "MIN_SPATIAL_UNITS",
    "ClusterLabel",
    "LisaParams",
    "LisaResult",
    "LisaSummary",
    "LisaUnitRow",
    "MoranGlobalParams",
    "MoranGlobalResult",
    "MoranGlobalSummary",
    "MoranScatterPoint",
    "SpatialInput",
    "lisa_local",
    "moran_global",
]
