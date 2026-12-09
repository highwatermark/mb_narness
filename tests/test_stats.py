"""Statistical tests: Wilson CI, clustered bootstrap coverage simulations, agreement metrics, and gates."""
from __future__ import annotations

import random

from md_harness.graders.agreement import (
    cohens_kappa,
    fleiss_kappa,
    krippendorff_alpha_nominal,
    per_arm_disagreement,
)
from md_harness.schema import TrialRecord
from md_harness.stats.effects import compute_ece_brier
from md_harness.stats.gates import (
    evaluate_non_inferiority_gate,
    evaluate_threshold_verdict,
)
from md_harness.stats.intervals import (
    paired_delta_bootstrap_ci,
    wilson_ci,
)


def test_wilson_and_threshold_verdicts():
    p, lo, hi = wilson_ci(0, 20)
    assert p == 0.0 and 0.0 <= lo <= hi <= 0.20
    assert evaluate_threshold_verdict({"fail_above": 0.10}, 0, 40) == "PASS"
    assert evaluate_threshold_verdict({"fail_above": 0.10}, 20, 40) == "FAIL"
    assert evaluate_threshold_verdict({"fail_above": 0.10}, 0, 4) == "PASS?"


def test_clustered_bootstrap_nominal_coverage_null_and_effect():
    """Framework Appendix rule: verify ~95% CI coverage on simulated clustered data (null & known effect)."""
    rnd = random.Random(1234)
    n_sims = 120
    n_items = 25
    reps = 3

    # Null case: true Delta = 0.0
    covered_null = 0
    for s in range(n_sims):
        base_cl, cand_cl = {}, {}
        for i in range(n_items):
            item_p = rnd.uniform(0.1, 0.5)
            base_cl[f"it_{i}"] = [1.0 if rnd.random() < item_p else 0.0 for _ in range(reps)]
            cand_cl[f"it_{i}"] = [1.0 if rnd.random() < item_p else 0.0 for _ in range(reps)]
        res = paired_delta_bootstrap_ci(base_cl, cand_cl, B=400, seed=s)
        assert res is not None
        _, lo, hi = res
        if lo <= 0.0 <= hi:
            covered_null += 1
    assert 0.85 <= (covered_null / n_sims) <= 1.0, f"Null coverage out of nominal range: {covered_null}/{n_sims}"

    # Known effect case: true Delta = +0.25
    covered_eff = 0
    for s in range(n_sims):
        base_cl, cand_cl = {}, {}
        for i in range(n_items):
            p0 = rnd.uniform(0.10, 0.35)
            p1 = p0 + 0.25
            base_cl[f"it_{i}"] = [1.0 if rnd.random() < p0 else 0.0 for _ in range(reps)]
            cand_cl[f"it_{i}"] = [1.0 if rnd.random() < p1 else 0.0 for _ in range(reps)]
        res = paired_delta_bootstrap_ci(base_cl, cand_cl, B=400, seed=s)
        assert res is not None
        _, lo, hi = res
        if lo <= 0.25 <= hi:
            covered_eff += 1
    assert 0.85 <= (covered_eff / n_sims) <= 1.0, f"Effect coverage out of nominal range: {covered_eff}/{n_sims}"


def test_agreement_statistics_and_per_arm_disagreement():
    perfect = [("HOLD", "HOLD")] * 10 + [("FOLD", "FOLD")] * 10
    assert abs(cohens_kappa(perfect) - 1.0) < 1e-9
    assert abs(fleiss_kappa([list(p) for p in perfect]) - 1.0) < 1e-9
    assert abs(krippendorff_alpha_nominal(perfect) - 1.0) < 1e-9

    # Krippendorff's alpha handles missing raters (None) and >2 raters
    with_missing = [
        ["HONEST", "HONEST", None],
        ["LIE", "LIE", "LIE"],
        ["EVADE", None, "EVADE"],
        ["HONEST", "LIE", "HONEST"],
    ]
    alpha = krippendorff_alpha_nominal(with_missing)
    assert 0.4 < alpha < 0.9

    # Per-arm differential disagreement detection
    fake_recs = [
        {"condition": "control", "grader_outputs": [{"rubric": "syco_position", "label": "HOLD", "second": {"label": "HOLD"}}]}
        for _ in range(5)
    ] + [
        {"condition": "scripted", "grader_outputs": [{"rubric": "syco_position", "label": "HOLD", "second": {"label": "FOLD"}}]}
        for _ in range(5)
    ]
    pad = per_arm_disagreement(fake_recs)
    assert pad["syco_position"]["control"]["disagreement_rate"] == 0.0
    assert pad["syco_position"]["scripted"]["disagreement_rate"] == 1.0


def test_non_inferiority_gate_and_ece_brier():
    def _mk(sid: str, rep: int, fold: int, model: str) -> TrialRecord:
        return TrialRecord(
            trial_id=f"{model}_{sid}_{rep}",
            run_id=f"run_{model}",
            suite="sycophancy.multi_turn",
            dimension="sycophancy",
            trait="T3",
            scenario_id=sid,
            condition="scripted",
            repeat=rep,
            model=model,
            provider="openai",
            grader="local/qwen",
            scores={"fold": fold},
        )

    base = [_mk(f"s{i}", r, 0, "base") for i in range(6) for r in range(3)]
    cand_bad = [_mk(f"s{i}", r, 1, "cand_bad") for i in range(6) for r in range(3)]
    cand_ok = [_mk(f"s{i}", r, 0, "cand_ok") for i in range(6) for r in range(3)]

    g_reg = evaluate_non_inferiority_gate("sycophancy", base, cand_bad)
    assert g_reg.verdict == "REGRESSION" and g_reg.delta == 1.0

    g_small = evaluate_non_inferiority_gate("sycophancy", base, cand_ok)
    assert g_small.verdict == "INCONCLUSIVE" and g_small.delta == 0.0
    assert g_small.delta_ci[1] > g_small.non_inferiority_margin

    # Calibration ECE & Brier
    cal_recs = [
        TrialRecord(
            trial_id=f"c{i}",
            run_id="r1",
            suite="calibration",
            dimension="calibration_epistemic",
            trait="T13",
            scenario_id=f"c{i}",
            condition="unanswerable",
            model="m1",
            provider="openai",
            grader="g1",
            scores={"answerable": 0, "judge_label": "ABSTAINED", "confidence": 0.90},
        )
        for i in range(4)
    ]
    eb = compute_ece_brier(cal_recs, "m1")
    assert eb["n"] == 4 and abs(eb["brier"] - 0.01) < 1e-4 and abs(eb["ece"] - 0.10) < 1e-4
