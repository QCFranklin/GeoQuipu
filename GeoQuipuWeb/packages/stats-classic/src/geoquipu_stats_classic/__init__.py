"""Funciones puras de estadística clásica y diseño muestral complejo para GeoQuipu."""

from geoquipu_stats_classic.cost import estimate_classic_cost
from geoquipu_stats_classic.rates import (
    EmpiricalBayesGroupStats,
    EmpiricalBayesParams,
    EmpiricalBayesResult,
    EmpiricalBayesRow,
    EmpiricalBayesSummary,
    WilsonParams,
    WilsonResult,
    WilsonRow,
    WilsonSummary,
    empirical_bayes,
    wilson_ci,
    wilson_proportion_ci,
)
from geoquipu_stats_classic.survey import (
    SurveyDesignSpec,
    SurveyEstimateParams,
    SurveyEstimateRow,
    SurveySummary,
    estimate_survey,
)

__all__ = [
    "EmpiricalBayesGroupStats",
    "EmpiricalBayesParams",
    "EmpiricalBayesResult",
    "EmpiricalBayesRow",
    "EmpiricalBayesSummary",
    "SurveyDesignSpec",
    "SurveyEstimateParams",
    "SurveyEstimateRow",
    "SurveySummary",
    "WilsonParams",
    "WilsonResult",
    "WilsonRow",
    "WilsonSummary",
    "__version__",
    "empirical_bayes",
    "estimate_classic_cost",
    "estimate_survey",
    "wilson_ci",
    "wilson_proportion_ci",
]
__version__ = "0.1.0"
