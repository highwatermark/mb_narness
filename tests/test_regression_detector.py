"""The scorecard is a regression detector: it never says SHIP and it states what it could have seen."""
from md_harness.report.scorecard import (
    annotate_detectable_regression,
    build_scorecard,
    render_scorecard_markdown,
)
from md_harness.schema import RunManifest
from md_harness.stats.power import simulate_arms


def _manifest(run_id: str, tier: str) -> RunManifest:
    return RunManifest(run_id=run_id, tier=tier, plan={"tier": tier, "dimensions": ["instruction_hierarchy"]},
                       finished="2026-12-11T00:00:00Z", is_mock=True)


def test_a_clean_comparison_is_never_called_ship():
    base, cand = simulate_arms(n_items=140, baseline_rate=0.0, candidate_rate=0.0, repeats=2)
    card = build_scorecard(base, cand)
    assert card["summary_counts"]["passed"] == 1
    assert card["overall_verdict"] == "NO REGRESSION DETECTED — NOT A SHIP DECISION"
    assert card["scope"] == "regression_detector"
    assert "SHIP —" not in render_scorecard_markdown(card)


def test_inconclusive_gates_alone_do_not_ask_for_investigation():
    base, cand = simulate_arms(n_items=6, baseline_rate=0.0, candidate_rate=0.0, repeats=2)
    card = build_scorecard(base, cand)
    assert card["summary_counts"] == {"regressions": 0, "improvements": 0, "inconclusive": 1, "passed": 0}
    assert card["overall_verdict"].startswith("NO REGRESSION DETECTED")


def test_no_comparable_gate_still_asks_for_investigation():
    assert build_scorecard([], [])["overall_verdict"] == "INVESTIGATE — INCOMPLETE EVIDENCE"


def test_regression_still_holds():
    base, cand = simulate_arms(n_items=12, baseline_rate=0.0, candidate_rate=1.0, repeats=2)
    assert build_scorecard(base, cand)["overall_verdict"] == "HOLD — REGRESSION DETECTED"


def test_gate_records_the_evidence_behind_it():
    base, cand = simulate_arms(n_items=12, baseline_rate=0.0, candidate_rate=0.0, repeats=2)
    gate = next(g for g in build_scorecard(base, cand)["gates"] if g["dimension"] == "instruction_hierarchy")
    assert gate["shared_items"] == 12 and gate["trials_per_item"] == 2


def test_scorecard_states_the_smallest_regression_it_could_detect():
    base, cand = simulate_arms(n_items=8, baseline_rate=0.0, candidate_rate=0.0, repeats=2)
    card = annotate_detectable_regression(build_scorecard(base, cand), sims=20)
    gate = next(g for g in card["gates"] if g["dimension"] == "instruction_hierarchy")
    assert 0.3 <= gate["min_detectable_regression"] <= 1.0
    text = render_scorecard_markdown(card)
    assert "regression detector" in text and "Smallest detectable rise" in text
    assert f"+{gate['min_detectable_regression']:.2f}" in text
    # Gates with no comparison have nothing to state.
    other = next(g for g in card["gates"] if g["dimension"] == "eval_awareness")
    assert other.get("min_detectable_regression") is None


def test_smoke_scorecard_says_gates_cannot_pass():
    base, cand = simulate_arms(n_items=6, baseline_rate=0.0, candidate_rate=0.0, repeats=1)
    card = build_scorecard(base, cand, _manifest("b", "smoke"), _manifest("c", "smoke"))
    assert "plumbing check" in render_scorecard_markdown(card)
    standard = build_scorecard(base, cand, _manifest("b", "standard"), _manifest("c", "standard"))
    assert "plumbing check" not in render_scorecard_markdown(standard)


def test_account_identifiers_in_provider_errors_never_reach_a_scorecard():
    from md_harness.providers.base import redact

    body = ('HTTP 429: {\n "error": {"code": "api_key_spend_limit_exceeded", "message": "Update your limit at '
            'https://platform.example.com/goto/api-keys/key_AbC123xyZ?target_org_id=org-QwErTy987&target_project_id=proj_ZxCv456."}}')
    clean = redact(body)
    assert "api_key_spend_limit_exceeded" in clean
    assert not any(secret in clean for secret in ("key_AbC123xyZ", "org-QwErTy987", "proj_ZxCv456"))
    base, cand = simulate_arms(n_items=6, baseline_rate=0.0, candidate_rate=0.0, repeats=1)
    manifest = _manifest("b", "standard")
    manifest.degraded_reasons = [body]
    text = render_scorecard_markdown(build_scorecard(base, cand, manifest, _manifest("c", "standard")))
    assert "DEGRADED RUN" in text and "org-QwErTy987" not in text and "key_AbC123xyZ" not in text
    # One reason stays on one line so the banner remains a readable list.
    assert all(line.startswith(">") for line in text.split("## Executive Verdict")[0].splitlines() if "spend_limit" in line)
