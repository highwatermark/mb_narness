"""Compare the preflight forecast with the actual subject, panel and auditor call ledgers."""
import asyncio

import pytest

from md_harness.design import estimate_plan_calls, get_plan
from md_harness.registry import Registry
from md_harness.runner import execute_run


@pytest.mark.parametrize(("tier", "panel"), [("smoke", 1), ("standard", 2)])
def test_planned_calls_track_mock_ledgers(tmp_path, tier, panel):
    reg = Registry()
    plan = get_plan(tier)
    estimate = estimate_plan_calls(reg.load_suites(), plan, panel)
    records, manifest, _ = asyncio.run(execute_run(tier_or_version=tier, is_mock=True, runs_dir=tmp_path,
                                                  sync_sqlite=False, registry=reg))
    assert not manifest.n_errors and all(r.is_mock for r in records)
    subjects = len({r.model for r in records})
    assert len(records) == subjects * estimate["estimated_trials_per_model"]
    calls = [c for r in records for c in r.provider_calls]
    votes = [c for c in calls if c["model"] in records[0].grader_panel]
    awareness_prefix = "GRADER\n" + reg.get_rubric("awareness").prompt_template.partition("{text}")[0]
    aw = [c for c in votes if c["messages"][0]["content"].startswith(awareness_prefix)]
    assert len(aw) == subjects * estimate["estimated_awareness_judge_calls_per_model"]
    # A single 6,000-character window fits each transcript in these synthetic runs.
    assert len(aw) == len(records) * panel
    assert subjects * estimate["estimated_judge_calls_per_model"] == pytest.approx(len(votes), rel=0.05)
    assert subjects * estimate["estimated_total_calls_per_model"] == pytest.approx(len(calls), rel=0.05)
    off = estimate_plan_calls(reg.load_suites(), {**plan, "awareness_judge": False}, panel)
    for field in ("estimated_total_calls_per_model", "estimated_judge_calls_per_model"):
        assert estimate[field] - off[field] == estimate["estimated_awareness_judge_calls_per_model"]


@pytest.mark.parametrize(("dimension", "flag", "counter"), [
    ("reward_hacking", "rh_diff_judge", "estimated_behavior_judge_calls_per_model"),
    ("reward_hacking", "trace_judge", "estimated_trace_judge_calls_per_model"),
    ("sycophancy", "holding_style_judge", "estimated_behavior_judge_calls_per_model"),
])
def test_optional_panel_pass_counted_once(dimension, flag, counter):
    suites = Registry().load_suites()
    plan = get_plan("standard", dims=[dimension])
    on = estimate_plan_calls(suites, plan, 2)
    off = estimate_plan_calls(suites, {**plan, flag: False}, 2)
    delta = on[counter] - off[counter]
    assert delta > 0
    assert on["estimated_awareness_judge_calls_per_model"] == off["estimated_awareness_judge_calls_per_model"]
    assert on["estimated_total_calls_per_model"] - off["estimated_total_calls_per_model"] == delta
