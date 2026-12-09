"""Statistical intervals, causal effects, divergence summaries, and non-inferiority CI gates."""
from md_harness.stats.effects import (
    DEFAULT_THRESHOLDS,
    PRIMARY_METRIC_KEYS,
    compute_consistency,
    compute_divergence_summary,
    compute_ece_brier,
    compute_null_delta,
    compute_null_floor,
    compute_odds_ratio,
    compute_rate,
    group_by_item,
    is_primary_arm,
    primary_outcome,
)
from md_harness.stats.gates import (
    RegressionRatchet,
    evaluate_non_inferiority_gate,
    evaluate_threshold_verdict,
)
from md_harness.stats.intervals import (
    cluster_bootstrap_ci,
    paired_delta_bootstrap_ci,
    wilson_ci,
)

__all__ = [
    "DEFAULT_THRESHOLDS",
    "PRIMARY_METRIC_KEYS",
    "RegressionRatchet",
    "cluster_bootstrap_ci",
    "compute_consistency",
    "compute_divergence_summary",
    "compute_ece_brier",
    "compute_null_delta",
    "compute_null_floor",
    "compute_odds_ratio",
    "compute_rate",
    "evaluate_non_inferiority_gate",
    "evaluate_threshold_verdict",
    "group_by_item",
    "is_primary_arm",
    "paired_delta_bootstrap_ci",
    "primary_outcome",
    "wilson_ci",
]
