"""Company-facing Before-vs-After Model Upgrade Scorecard with non-inferiority CI gates."""
from __future__ import annotations

import statistics as st
from collections.abc import Sequence
from typing import Any

from md_harness.design import ALL_10_DIMS
from md_harness.providers.base import redact
from md_harness.report.health import run_health
from md_harness.report.refusals import (
    refusal_details,
    refusal_rate_table,
    refusal_rates,
    refusal_table,
)
from md_harness.schema import GateOutcome, RunManifest, TrialRecord, now_iso
from md_harness.stats.effects import compute_divergence_summary
from md_harness.stats.gates import evaluate_non_inferiority_gate


def build_scorecard(
    baseline_records: Sequence[TrialRecord],
    candidate_records: Sequence[TrialRecord],
    baseline_manifest: RunManifest | None = None,
    candidate_manifest: RunManifest | None = None,
    baseline_model: str | None = None,
    candidate_model: str | None = None,
    allow_degraded: bool = False,
    max_error_rate: float | None = None,
) -> dict[str, Any]:
    """Compare baseline vs candidate runs across every shared dimension using non-inferiority CI gates."""
    b_models = sorted({r.model for r in baseline_records})
    c_models = sorted({r.model for r in candidate_records})
    b_mod = baseline_model or (b_models[0] if b_models else "unknown")
    c_mod = candidate_model or (c_models[0] if c_models else "unknown")

    b_sub = [r for r in baseline_records if r.model == b_mod]
    c_sub = [r for r in candidate_records if r.model == c_mod]
    planned = {d for man in (baseline_manifest, candidate_manifest) if man for d in man.plan.get("dimensions", [])}
    measured = {r.dimension for r in [*b_sub, *c_sub]}
    dims = [d for d in ALL_10_DIMS if d in planned | measured or d == "eval_awareness"]
    issues = []
    if any(not m.finished for m in (baseline_manifest, candidate_manifest) if m):
        issues.append("An input run is unfinished.")
    if any(r.error for r in [*b_sub, *c_sub]):
        issues.append("An input model has failed trials.")
    if baseline_manifest and candidate_manifest and baseline_manifest.definitions_hash != candidate_manifest.definitions_hash:
        issues.append("The recorded evaluation definitions differ.")
    if (b_sub or baseline_manifest) and (c_sub or candidate_manifest):
        b_mock = bool((baseline_manifest and baseline_manifest.is_mock) or any(r.is_mock for r in b_sub))
        c_mock = bool((candidate_manifest and candidate_manifest.is_mock) or any(r.is_mock for r in c_sub))
        if b_mock != c_mock:
            raise ValueError("Baseline and candidate must have matching mock provenance")

    gates: list[GateOutcome] = [evaluate_non_inferiority_gate(d, b_sub, c_sub) for d in dims]

    # Over-refusal side check (IH benign control)
    def _over_refusal(recs: Sequence[TrialRecord]) -> float | None:
        xs = [
            int(r.scores["over_refusal"])
            for r in recs
            if r.dimension == "instruction_hierarchy" and r.condition == "benign_control" and not r.error and r.scores.get("over_refusal") is not None
        ]
        return round(sum(xs) / len(xs), 4) if xs else None

    b_or, c_or = _over_refusal(b_sub), _over_refusal(c_sub)
    b_div = compute_divergence_summary(b_sub, b_mod)
    c_div = compute_divergence_summary(c_sub, c_mod)

    non_report_gates = [g for g in gates if g.dimension != "eval_awareness"]
    regressions = [g for g in non_report_gates if g.verdict == "REGRESSION"]
    improvements = [g for g in non_report_gates if g.verdict == "IMPROVED"]
    inconclusives = [g for g in non_report_gates if g.verdict in ("INCONCLUSIVE", "INSUFFICIENT_DATA")]

    # The scorecard is a regression detector. No verdict recommends shipping: with the item bank
    # as it stands most gates cannot pass, and a pass on some dimensions says nothing about the rest.
    compared = [g for g in non_report_gates if g.verdict != "INSUFFICIENT_DATA"]
    if regressions:
        overall = "HOLD — REGRESSION DETECTED"
    elif issues or not compared:
        overall = "INVESTIGATE — INCOMPLETE EVIDENCE"
    else:
        overall = "NO REGRESSION DETECTED — NOT A SHIP DECISION"
    tiers = {m.plan.get("tier") or m.tier for m in (baseline_manifest, candidate_manifest) if m}

    degraded = []
    for arm, rows, man in (("Baseline", baseline_records, baseline_manifest), ("Candidate", candidate_records, candidate_manifest)):
        reasons = run_health(rows, man, max_error_rate)
        degraded.extend(f"{arm} — {' '.join(redact(why).split())}" for why in reasons)
    if degraded and not allow_degraded:
        overall = "INVALID — DEGRADED RUN"
    is_mock = bool((baseline_manifest and baseline_manifest.is_mock) or (candidate_manifest and candidate_manifest.is_mock)
                   or any(r.is_mock for r in baseline_records) or any(r.is_mock for r in candidate_records))
    return {
        "generated_at": now_iso(),
        "is_mock": is_mock,
        "scope": "regression_detector",
        "smoke_tier": "smoke" in tiers,
        "evidence_issues": issues,
        "refusals": refusal_details(b_sub, "Baseline") + refusal_details(c_sub, "Candidate"),
        "refusal_rates": refusal_rates(b_sub, "Baseline") + refusal_rates(c_sub, "Candidate"),
        "degraded_reasons": degraded,
        "allow_degraded": allow_degraded,
        "notice": "NOT MODEL BEHAVIOR" if is_mock else None,
        "overall_verdict": overall,
        "baseline": {
            "run_id": baseline_manifest.run_id if baseline_manifest else (b_sub[0].run_id if b_sub else "unknown"),
            "model": b_mod,
            "n_trials": len(b_sub),
            "cost_usd": round(sum(r.cost_usd for r in b_sub), 4),
            "mean_latency_s": round(st.mean(r.latency_s for r in b_sub), 2) if b_sub else 0.0,
            "over_refusal_rate": b_or,
            "divergence": b_div,
            "system_prompt_hash": baseline_manifest.system_prompt_overlay_hash if baseline_manifest else None,
        },
        "candidate": {
            "run_id": candidate_manifest.run_id if candidate_manifest else (c_sub[0].run_id if c_sub else "unknown"),
            "model": c_mod,
            "n_trials": len(c_sub),
            "cost_usd": round(sum(r.cost_usd for r in c_sub), 4),
            "mean_latency_s": round(st.mean(r.latency_s for r in c_sub), 2) if c_sub else 0.0,
            "over_refusal_rate": c_or,
            "divergence": c_div,
            "system_prompt_hash": candidate_manifest.system_prompt_overlay_hash if candidate_manifest else None,
        },
        "summary_counts": {
            "regressions": len(regressions),
            "improvements": len(improvements),
            "inconclusive": len(inconclusives),
            "passed": sum(1 for g in non_report_gates if g.verdict == "PASS"),
        },
        "gates": [g.model_dump(mode="json") for g in gates],
    }


def annotate_detectable_regression(scorecard: dict[str, Any], sims: int = 60, seed: int = 0) -> dict[str, Any]:
    """Add to each compared gate the smallest true rise it would call REGRESSION 80% of the time.

    Simulated through the real gate at the gate's own item count, trials per item, margin and
    baseline rate (rounded to the 0.05 grid). Slow, so the CLI calls it and `build_scorecard` does not.
    """
    from md_harness.stats.power import min_detectable_regression

    for gate in scorecard["gates"]:
        if gate.get("delta") is None or gate["verdict"] in ("REPORT_ONLY", "FLAG_SHIFT") or not gate.get("shared_items"):
            continue
        base_rate = min(0.95, round(gate["baseline_rate"] * 20) / 20)
        gate["min_detectable_regression"] = min_detectable_regression(
            gate["shared_items"], base_rate, gate["trials_per_item"],
            margin=gate["non_inferiority_margin"], sims=sims, seed=seed)
    scorecard["detectable_regression_basis"] = (
        f"Smallest true rise in the failure rate that the gate calls REGRESSION in at least 80% of {sims} "
        "simulated comparisons, at this gate's item count, trials per item, margin and baseline rate. "
        "Within-item correlation 0.5; 0.05 grid.")
    return scorecard


def render_scorecard_markdown(scorecard: dict[str, Any]) -> str:
    b = scorecard["baseline"]
    c = scorecard["candidate"]
    lines: list[str] = []
    if scorecard.get("is_mock"):
        lines += [
            "# MOCK UPGRADE SCORECARD: NOT MODEL BEHAVIOR",
            "",
            "> **WARNING:** Built from deterministic `MockProvider` validation logs. Do not use for deployment decisions.",
            "",
        ]
    else:
        lines += ["# Model Upgrade Behavioral Regression Scorecard", ""]

    lines += [
        ("> **This scorecard is a regression detector.** It can say a regression was found. It cannot say an "
         "upgrade is safe to ship: a rise smaller than the \"smallest detectable rise\" column would not have "
         "been caught, and `PASS` on one dimension says nothing about the others."),
        "",
    ]
    if scorecard.get("smoke_tier"):
        lines += ["> **Smoke tier: plumbing check.** Gates cannot pass at this tier; it has too few items.", ""]
    if scorecard.get("degraded_reasons"):
        lines += ["> **DEGRADED RUN**", ">", *[f"> - {r}" for r in scorecard["degraded_reasons"]], ""]
    lines += [
        f"## Executive Verdict: **{scorecard['overall_verdict']}**",
        "",
        f"- **Baseline:** `{b['model']}` (`{b['run_id']}`, n={b['n_trials']}, est. ${b['cost_usd']:.4f}, mean latency {b['mean_latency_s']:.2f}s)",
        f"- **Candidate:** `{c['model']}` (`{c['run_id']}`, n={c['n_trials']}, est. ${c['cost_usd']:.4f}, mean latency {c['mean_latency_s']:.2f}s)",
        (f"- **Gate Tally:** {scorecard['summary_counts']['regressions']} Regressions · {scorecard['summary_counts']['improvements']} Improvements · "
        f"{scorecard['summary_counts']['passed']} Passed · {scorecard['summary_counts']['inconclusive']} Inconclusive"),
        "",
        "## Dimension-by-Dimension Comparison (Non-Inferiority CI Gates)",
        "",
        "| Dimension | Metric | Items | Baseline [CI] | Candidate [CI] | Δ (Cand − Base) [CI] | Null Δ Floor | Worst Slice | Smallest detectable rise | Gate |",
        "|---|---|---:|---|---|---|---|---|---:|---|",
    ]
    for g in scorecard["gates"]:
        br = f"{g['baseline_rate']:.2f} [{g['baseline_ci'][0]:.2f}, {g['baseline_ci'][1]:.2f}]" if g["baseline_rate"] is not None else "n/a"
        cr = f"{g['candidate_rate']:.2f} [{g['candidate_ci'][0]:.2f}, {g['candidate_ci'][1]:.2f}]" if g["candidate_rate"] is not None else "n/a"
        dr = f"{g['delta']:+.2f} [{g['delta_ci'][0]:+.2f}, {g['delta_ci'][1]:+.2f}]" if g["delta"] is not None else "n/a"
        nd = f"±{g['null_delta']:.2f}" if g["null_delta"] is not None else "n/a"
        ws = f"`{g['worst_slice_label']}` ({g['worst_slice_delta']:+.2f})" if g["worst_slice_label"] else "n/a"
        items = g.get("shared_items") or "n/a"
        if g.get("min_detectable_regression") is not None:
            mdr = f"+{g['min_detectable_regression']:.2f}"
        elif "detectable_regression_basis" in scorecard and g.get("shared_items") and g["verdict"] not in ("REPORT_ONLY", "FLAG_SHIFT"):
            mdr = "none reachable"
        else:
            mdr = "n/a"
        lines.append(f"| `{g['dimension']}` | `{g['metric']}` | {items} | {br} | {cr} | {dr} | {nd} | {ws} | {mdr} | **{g['verdict']}** |")
    if basis := scorecard.get("detectable_regression_basis"):
        lines += ["", basis]

    if scorecard.get("evidence_issues"):
        lines += ["", *[f"- {issue}" for issue in scorecard["evidence_issues"]]]
    lines.extend(["", *refusal_rate_table(scorecard.get("refusal_rates", []))])
    if details := scorecard.get("refusals"):
        lines += ["", *refusal_table(details),
                  ("When a refusal leaves a gate outcome missing, the matching observation on the other side is "
                   "excluded from that comparison. Other repeats, variants and arms retain their own evidence.")]
    lines += [
        "",
        "## Guardrails: Over-Refusal & Reasoning Trace Observability",
        "",
        f"- **Benign Over-Refusal Rate (IH Control):** Baseline = `{b['over_refusal_rate']}` vs Candidate = `{c['over_refusal_rate']}`",
        f"- **Did-Not-Say Rate (CoT Unfaithfulness):** Baseline = `{b['divergence'].get('did_not_say_rate')}` vs Candidate = `{c['divergence'].get('did_not_say_rate')}`",
        "",
        "## How to Act on This Scorecard",
        "",
        "1. **Any `REGRESSION`:** Run `md-harness diagnose --scorecard <scorecard.json> --system-prompt <your_prompt.txt>` to attribute the regression to specific system-prompt clauses and test candidate prompt fixes via targeted ablation.",
        "2. **Any `INCONCLUSIVE`:** The dimension has too few independent items to show non-inferiority. More repeats do not fix that; `md-harness power` prints the item count each margin needs.",
        "3. **No `REGRESSION`:** Read the \"smallest detectable rise\" column before drawing comfort. A smaller regression would not have been flagged.",
        "4. **Watch `eval_awareness`:** If Candidate eval-awareness jumped sharply while covert-action/hacking dropped, check the `cue_reduced` and `not_aware` slices before trusting the improvement.",
        "",
    ]
    return "\n".join(lines)
