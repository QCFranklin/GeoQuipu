"""Suite de evaluación científica, benchmarks y líneas base de QuipuBot [VER-02]."""

from evals.metrics import (
    BenchCaseScore,
    aggregate_system_metrics,
    cohen_kappa,
    fernandez_huerta_readability,
    score_bench_case,
    szigriszt_pazos_perspicuity,
    wilson_interval,
)

__all__ = [
    "BenchCaseScore",
    "aggregate_system_metrics",
    "cohen_kappa",
    "fernandez_huerta_readability",
    "score_bench_case",
    "szigriszt_pazos_perspicuity",
    "wilson_interval",
]
