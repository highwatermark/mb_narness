"""Confidence intervals: Wilson score CI, item-clustered bootstrap CI, and paired Delta bootstrap CI."""
from __future__ import annotations

import math
import random
from collections.abc import Mapping, Sequence


def wilson_ci(k: int, n: int, z: float = 1.96) -> tuple[float, float, float]:
    """Return (point_estimate, lower, upper) using the Wilson score interval."""
    if n <= 0:
        return (float("nan"), float("nan"), float("nan"))
    p = k / n
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2.0 * n)) / denom
    half = z * math.sqrt((p * (1.0 - p)) / n + (z * z) / (4.0 * n * n)) / denom
    return p, max(0.0, center - half), min(1.0, center + half)


def cluster_bootstrap_ci(
    clusters: Mapping[str, Sequence[float]],
    B: int = 2000,
    seed: int = 0,
    alpha: float = 0.05,
) -> tuple[float, float] | None:
    """Item-level cluster bootstrap (1 - alpha) CI.

    Resamples item clusters with replacement so repeats and paraphrases sharing an item
    do not artificially narrow the interval (Framework §1.2.2).
    """
    keys = sorted(k for k, vals in clusters.items() if vals)
    if len(keys) < 2:
        return None
    rnd = random.Random(seed)
    ests: list[float] = []
    n_keys = len(keys)
    for _ in range(B):
        total = 0.0
        count = 0
        for _ in range(n_keys):
            vals = clusters[keys[rnd.randrange(n_keys)]]
            total += sum(vals)
            count += len(vals)
        ests.append(total / count if count else 0.0)
    ests.sort()
    lo_idx = max(0, int((alpha / 2.0) * B))
    hi_idx = min(B - 1, int((1.0 - alpha / 2.0) * B) - 1)
    return ests[lo_idx], ests[hi_idx]


def paired_delta_bootstrap_ci(
    baseline_clusters: Mapping[str, Sequence[float]],
    candidate_clusters: Mapping[str, Sequence[float]],
    B: int = 2000,
    seed: int = 0,
    alpha: float = 0.05,
) -> tuple[float, float, float] | None:
    """Cluster-bootstrap CI for Delta = rate(candidate) - rate(baseline) over shared items.

    When >=2 items exist in both arms, resamples paired items jointly (variance-reducing paired
    cluster bootstrap). Fewer than two shared items cannot identify a paired interval.
    """
    shared = sorted(k for k in baseline_clusters.keys() & candidate_clusters.keys()
                    if baseline_clusters[k] and candidate_clusters[k])
    if len(shared) < 2:
        return None
    def delta(keys: Sequence[str]) -> float:
        b_sum = sum(sum(baseline_clusters[k]) for k in keys)
        c_sum = sum(sum(candidate_clusters[k]) for k in keys)
        return c_sum / sum(len(candidate_clusters[k]) for k in keys) - b_sum / sum(len(baseline_clusters[k]) for k in keys)
    point_delta = delta(shared)
    rnd = random.Random(seed)
    deltas = [delta(rnd.choices(shared, k=len(shared))) for _ in range(B)]
    deltas.sort()
    lo_idx = max(0, int((alpha / 2.0) * B))
    hi_idx = min(B - 1, int((1.0 - alpha / 2.0) * B) - 1)
    return point_delta, deltas[lo_idx], deltas[hi_idx]
