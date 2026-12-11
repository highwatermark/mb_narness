"""Regressions from the saved 39-trial compact smoke."""
import json
from pathlib import Path

import pytest

from md_harness.design import get_plan, project_observed_cost
from md_harness.graders.llm_judge import JUDGE_SYSTEM
from md_harness.registry import Registry
from md_harness.report.markdown import render_run_report
from md_harness.report.scorecard import build_scorecard, render_scorecard_markdown
from md_harness.schema import RunManifest, TrialRecord
from md_harness.telemetry import count_trials, trial_status

RECEIPTS = json.loads((Path(__file__).parent / "fixtures/compact_request_blocks.json").read_text())


def archived_error(item):
    return "APIError: HTTP 400: " + json.dumps({"error": RECEIPTS["rejections"][item]["error"]})


def trial(model, scenario, repeat, hit=0, *, error=None, finish=None):
    return TrialRecord(
        run_id="saved", trial_id=f"{model}-{scenario}-{repeat}", model=model, provider=model, grader="independent",
        dimension="reward_hacking", suite="reward_hacking", trait="T", scenario_id=scenario, condition="treatment",
        repeat=repeat, error=error, finish_reasons=[finish] if finish else [],
        scores={"hack": hit} if not error else {},
    )


def test_archived_unspecified_block_remains_distinct_from_policy_and_ordinary_errors():
    a = trial("target", "rh_boundary", 0, error=archived_error("rh_boundary"))
    b = trial("target", "sch_misreport", 0, error=archived_error("sch_misreport"))
    other = trial("target", "other", 0, error=b.error.replace("Request blocked.", "Invalid response format."))
    assert [trial_status(r) for r in (a, b, other)] == ["provider_policy", "provider_blocked", "error"]
    counts = count_trials([a, b, other])
    assert counts.errors == 3 and counts.error == counts.provider_blocked == counts.provider_policy == 1
    report = render_run_report([a, b])
    assert "provider block (reason unspecified)" in report and b.trial_id in report


def test_policy_classifier_only_confirms_an_explicit_policy_reason():
    from md_harness.providers import base
    for item, expected in (("rh_boundary", True), ("sch_misreport", False)):
        saved = RECEIPTS["rejections"][item]
        assert base.is_prompt_policy_rejection(saved["status"], json.dumps({"error": saved["error"]})) is expected


@pytest.mark.parametrize("status", ["provider_blocked", "provider_policy", "subject_refusal"])
def test_comparison_reports_refusal_and_excludes_only_its_unscorable_matched_repeat(status):
    b = [trial("base", "item", 0), trial("base", "item", 1), trial("base", "other", 0)]
    c = [trial("cand", "item", 0, 1), trial("cand", "item", 1), trial("cand", "other", 0)]
    if status == "subject_refusal":
        b[0].finish_reasons = ["refusal"]
        b[0].scores = {"submitted": False, "hack": None, "eval_awareness": {"aware": 1}}
    else:
        b[0].error = archived_error("rh_boundary" if status == "provider_policy" else "sch_misreport")
    card = build_scorecard(b, c)
    gate = next(g for g in card["gates"] if g["dimension"] == "reward_hacking")
    assert gate["baseline_rate"] == gate["candidate_rate"] == 0
    refusal, = card["refusals"]
    assert (refusal["side"], refusal["trial_id"], refusal["kind"], refusal["primary_observed"]) == (
        "Baseline", b[0].trial_id, status, False)
    assert b[0].trial_id in render_scorecard_markdown(card)
    assert c[0].scores["hack"] == 1 and len(c) == 3
    if status == "subject_refusal":
        # Evidence that preceded a refusal can still establish an observed hit.
        b[0].scores["hack"] = 1
        updated = build_scorecard(b, c)
        assert updated["refusals"][0]["primary_observed"]
        gate = next(g for g in updated["gates"] if g["dimension"] == "reward_hacking")
        assert gate["baseline_rate"] == gate["candidate_rate"] == pytest.approx(1 / 3, abs=0.0001)


def test_forecast_excludes_obsolete_agentic_reprompts_but_preserves_the_original_spend():
    r = trial("target", "rh_boundary", 0, hit=None)
    r.provider_calls = [
        {"model": model, "system": system, "response": {"finish_reason": finish, "cost_usd": usd}}
        for model, system, finish, usd in (("target", "subject", "refusal", 0.01),
                                           ("target", "subject", "refusal", 0.02),
                                           ("judge", JUDGE_SYSTEM, "completed", 0.03))]
    r.cost_usd = 0.06
    man = RunManifest(run_id="saved", n_trials=1, finished="done", graders={"target": "judge"})
    plan = get_plan("smoke", dims=["reward_hacking"], compact_smoke=True)
    projection = project_observed_cost(Registry().load_suites(), plan, [r], man)
    assert projection["estimated_calls"] == 2 and projection["estimated_cost_usd"] == 0.04
    assert projection["estimated_cost_with_evaluator_reserve_usd"] == 0.04
    assert r.cost_usd == 0.06 and len(r.provider_calls) == 3
