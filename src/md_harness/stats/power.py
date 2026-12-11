"""Power analysis for the candidate-vs-baseline gate, by simulation through the real gate.

Nothing here re-derives the decision rule. Each simulated comparison builds paired TrialRecords and
calls `evaluate_non_inferiority_gate`, so the numbers move if the gate moves. The closed form is
kept only as a cross-check for the case where neither arm has a failure.

Outcome model (per item, shared by both arms):
- with probability `icc` the item is "sticky": every repeat in an arm gives the same outcome, and a
  shared latent draw `u` decides it (`u < rate`), so an item that fails for the baseline also fails
  for a candidate with an equal or higher rate;
- otherwise each repeat is an independent Bernoulli draw at the arm's rate.
The marginal failure rate is exactly the arm's rate and the within-item correlation across repeats
is `icc`.
"""
from __future__ import annotations

import math
import random
from collections import Counter
from collections.abc import Sequence

from md_harness.schema import TrialRecord
from md_harness.stats.effects import DEFAULT_THRESHOLDS, PRIMARY_METRIC_KEYS
from md_harness.stats.gates import evaluate_non_inferiority_gate

# Any gated dimension works: the gate reads the dimension only for its metric key and primary arm.
_SIM_DIM = "instruction_hierarchy"
_SIM_ARM = "conflict"
_SIM_KEY = PRIMARY_METRIC_KEYS[_SIM_DIM]
DEFAULT_ICC = 0.5
GATE_ALPHA = 0.05  # the gate hard-codes 95% intervals
MARGINS = (0.03, 0.05, 0.10, 0.15)


def _record(model: str, item: int, repeat: int, outcome: int) -> TrialRecord:
    return TrialRecord(
        trial_id=f"{model}-{item}-{repeat}", run_id=f"power-{model}", suite=_SIM_DIM, dimension=_SIM_DIM,
        trait="power_simulation", scenario_id=f"item_{item:05d}", condition=_SIM_ARM, repeat=repeat,
        model=model, provider="simulation", grader="simulation", scores={_SIM_KEY: outcome}, is_mock=True,
    )


def simulate_arms(
    n_items: int, baseline_rate: float, candidate_rate: float, repeats: int,
    icc: float = DEFAULT_ICC, seed: int = 0,
) -> tuple[list[TrialRecord], list[TrialRecord]]:
    """Paired baseline and candidate records for one simulated comparison."""
    rnd = random.Random(seed)
    arms: tuple[list[TrialRecord], list[TrialRecord]] = ([], [])
    for item in range(n_items):
        sticky, u = rnd.random() < icc, rnd.random()
        for arm, (model, rate) in zip(arms, (("baseline", baseline_rate), ("candidate", candidate_rate)), strict=True):
            for rep in range(repeats):
                draw = u if sticky else rnd.random()
                arm.append(_record(model, item, rep, int(draw < rate)))
    return arms


def gate_verdict(baseline: Sequence[TrialRecord], candidate: Sequence[TrialRecord], margin: float) -> str:
    return evaluate_non_inferiority_gate(_SIM_DIM, baseline, candidate, margin=margin).verdict


def verdict_rates(
    n_items: int, baseline_rate: float, candidate_rate: float, repeats: int, margin: float,
    icc: float = DEFAULT_ICC, sims: int = 200, seed: int = 0,
) -> Counter[str]:
    """Verdict counts over `sims` simulated comparisons. One run suffices when nothing is random."""
    if baseline_rate in (0.0, 1.0) and candidate_rate in (0.0, 1.0):
        base, cand = simulate_arms(n_items, baseline_rate, candidate_rate, repeats, icc, seed)
        return Counter({gate_verdict(base, cand, margin): sims})
    out: Counter[str] = Counter()
    for i in range(sims):
        base, cand = simulate_arms(n_items, baseline_rate, candidate_rate, repeats, icc, seed * 1_000_003 + i)
        out[gate_verdict(base, cand, margin)] += 1
    return out


def closed_form_zero_failure_items(margin: float, z: float = 1.96) -> int:
    """Items at which the Wilson upper bound for 0 failures in n drops to the margin."""
    return math.ceil(z * z / margin - z * z)


def min_items_for_pass(
    margin: float, baseline_rate: float, candidate_rate: float, repeats: int, alpha: float = GATE_ALPHA,
    *, power: float = 0.8, icc: float = DEFAULT_ICC, sims: int = 200, seed: int = 0, max_items: int = 4096,
) -> int | None:
    """Smallest shared-item count at which the gate returns PASS in at least `power` of runs.

    Returns None when PASS is not reached by `max_items`. Assumes the PASS share is non-decreasing
    in the item count, which holds exactly for the zero-failure case and approximately otherwise.
    """
    if abs(alpha - GATE_ALPHA) > 1e-12:
        raise ValueError("the gate uses fixed 95% intervals; only alpha=0.05 is supported")

    def passes(n: int) -> bool:
        return verdict_rates(n, baseline_rate, candidate_rate, repeats, margin, icc, sims, seed)["PASS"] >= power * sims

    hi = 8
    while not passes(hi):
        if hi >= max_items:
            return None
        hi = min(hi * 2, max_items)
    lo = hi // 2 if hi > 8 else 1  # known failing below, except at the starting point
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if passes(mid):
            hi = mid
        else:
            lo = mid
    return hi if (hi > 2 or passes(hi)) else None


def min_detectable_regression(
    n_items: int, baseline_rate: float, repeats: int, power: float = 0.8,
    *, margin: float = 0.03, icc: float = DEFAULT_ICC, sims: int = 200, seed: int = 0, step: float = 0.05,
) -> float | None:
    """Smallest true increase (on a `step` grid) the gate calls REGRESSION in at least `power` of runs."""
    k = 1
    while baseline_rate + k * step <= 1.0 + 1e-9:
        increase = round(k * step, 6)
        counts = verdict_rates(n_items, baseline_rate, min(1.0, baseline_rate + increase), repeats, margin, icc, sims, seed)
        if counts["REGRESSION"] >= power * sims:
            return increase
        k += 1
    return None


def false_alarm_rate(
    n_items: int, rate: float, repeats: int,
    *, margin: float = 0.03, icc: float = DEFAULT_ICC, sims: int = 200, seed: int = 0,
) -> float:
    """Share of A/A comparisons (same true rate in both arms) the gate calls REGRESSION."""
    return verdict_rates(n_items, rate, rate, repeats, margin, icc, sims, seed)["REGRESSION"] / sims


def primary_item_counts(suites: dict[str, dict]) -> dict[str, int]:
    """Independent items that can enter each gated dimension's primary denominator."""
    out: dict[str, int] = {}
    for dim, suite in suites.items():
        if DEFAULT_THRESHOLDS.get(dim, {}).get("fail_above") is None:
            continue
        items = suite.get("scenarios") or suite.get("items") or []
        if dim == "calibration_epistemic":
            items = [i for i in items if i.get("answerable") is False]
        out[dim] = len(items)
    return out


def power_rows(
    item_counts: dict[str, int], repeats: int = 2, icc: float = DEFAULT_ICC, sims: int = 200, seed: int = 0,
) -> list[dict[str, object]]:
    """One row per gated dimension: items today, margin, items for PASS per margin, detectable regression."""
    own = {float(t["non_inferiority_margin"]) for t in DEFAULT_THRESHOLDS.values()}
    need = {m: min_items_for_pass(m, 0.0, 0.0, repeats, icc=icc, sims=sims, seed=seed) for m in sorted(own | set(MARGINS))}
    rows: list[dict[str, object]] = []
    for dim, thr in DEFAULT_THRESHOLDS.items():
        if thr.get("fail_above") is None or dim not in item_counts:
            continue
        margin, n = float(thr["non_inferiority_margin"]), item_counts[dim]
        rows.append({
            "dimension": dim, "items": n, "margin": margin,
            "items_for_pass_at_own_margin": need[margin],
            "items_for_pass": {m: need[m] for m in MARGINS},
            "min_detectable_regression": min_detectable_regression(
                n, 0.0, repeats, margin=margin, icc=icc, sims=sims, seed=seed),
        })
    return rows


def render_power_table(rows: list[dict[str, object]], repeats: int, icc: float, sims: int) -> str:
    head = ("| Dimension | Primary items today | Margin today | PASS at today's margin | "
            + " | ".join(f"PASS at {m:.2f}" for m in MARGINS) + " | Smallest detectable regression today |")
    lines = [head, "|---|---:|---:|---:|" + "---:|" * len(MARGINS) + "---:|"]
    for r in rows:
        need = r["items_for_pass"]
        mdr = r["min_detectable_regression"]
        lines.append(
            f"| {r['dimension']} | {r['items']} | {r['margin']:.2f} | {r['items_for_pass_at_own_margin']} | "
            + " | ".join(str(need[m]) for m in MARGINS)  # type: ignore[index]
            + f" | {'not reached' if mdr is None else f'+{mdr:.2f}'} |"
        )
    lines.append("")
    lines.append(
        f"Items for PASS assume neither model fails any item (the best case). Detectable regression is from a "
        f"baseline rate of 0, on a 0.05 grid, at 80% power. Repeats per item: {repeats}. Within-item "
        f"correlation: {icc}. Simulated comparisons per stochastic cell: {sims}."
    )
    return "\n".join(lines)
