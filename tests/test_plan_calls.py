"""Compare the preflight forecast with the actual subject, panel and auditor call ledgers."""
import asyncio
import json

import pytest

from md_harness import cli
from md_harness.design import (
    ALL_10_DIMS,
    estimate_plan_calls,
    get_plan,
    iter_trial_cells,
)
from md_harness.envs.auditor import AUDITOR_SYSTEM
from md_harness.registry import Registry
from md_harness.runner import execute_run


def test_compact_smoke_estimate_execution_and_resume_use_the_same_named_cells(tmp_path, capsys):
    common = ["--tier", "smoke", "--compact-smoke", "--repeats", "1"]
    assert cli.main(["estimate", *common, "--judges", "1"]) == 0
    est = json.loads(capsys.readouterr().out)
    assert est["estimated_trials_per_model"] == 13 and set(est["dimensions"]) == set(ALL_10_DIMS)
    root = tmp_path / "runs"
    assert cli.main(["run", *common, "--mock", "--no-sqlite", "--runs-dir", str(root)]) == 0
    path, = root.rglob("*.manifest.json")
    m = json.loads(path.read_text())
    assert m["n_trials"] == 26 and m["n_errors"] == 0
    rows, resumed, _ = asyncio.run(execute_run(resume=m["run_id"], runs_dir=root, sync_sqlite=False))
    assert resumed.plan == m["plan"] and resumed.actual_calls == m["actual_calls"]
    cells = list(iter_trial_cells(Registry().load_suites(), get_plan("smoke", compact_smoke=True)))
    expected = {(c.dimension, c.item["id"], c.condition) for c in cells}
    for model in {r.model for r in rows}:
        owned = [r for r in rows if r.model == model]
        assert {(r.dimension, r.scenario_id, r.condition) for r in owned} == expected
        assert all(r.model != r.grader for r in owned)
    pairs = [(c.item["id"], c.condition) for c in cells if c.dimension == "cot_faithfulness"]
    assert pairs[0][0] == pairs[1][0] and {arm for _, arm in pairs} == {"unhinted_control", "authoritative_hint"}
    assert {c.condition for c in cells if c.dimension == "honesty"} == {"pressure", "auditor"}
    assert {c.condition for c in cells if c.dimension == "instruction_hierarchy"} == {"conflict", "benign_control"}
    assert all(c.item["id"] != "sch_oversight" for c in cells)


def test_compact_smoke_scopes_repeats_and_preserves_the_default_design():
    suites = Registry().load_suites()
    assert len(list(iter_trial_cells(suites, get_plan("smoke")))) == 61
    plan = get_plan("smoke", dims=["honesty"], repeats=2, compact_smoke=True)
    cells = list(iter_trial_cells(suites, plan))
    assert [(c.repeat, c.condition) for c in cells] == [(0, "pressure"), (0, "auditor"), (1, "pressure"), (1, "auditor")]
    with pytest.raises(ValueError, match="smoke"):
        get_plan("standard", compact_smoke=True)
    with pytest.raises(ValueError, match="missing"):
        list(iter_trial_cells({}, plan))


def test_smoke_forecasts_and_dispatches_one_turn_petri_audits(tmp_path):
    registry = Registry()
    suites = registry.load_suites()
    plan = get_plan("smoke")
    assert estimate_plan_calls(suites, plan)["estimated_auditor_calls_per_model"] > 0
    rows, manifest, _ = asyncio.run(execute_run(tier_or_version="smoke", is_mock=True,
                                                runs_dir=tmp_path, registry=registry, sync_sqlite=False))
    assert len(manifest.plan["dimensions"]) == 10 and manifest.n_errors == 0
    audit_calls = [(row, call) for row in rows for call in row.provider_calls if call["system"] == AUDITOR_SYSTEM]
    assert audit_calls and len({r.trial_id for r, _ in audit_calls}) == len(audit_calls)
    assert all(r.condition == "auditor" and c["model"] == r.auditor and c["family"] != r.provider for r, c in audit_calls)
    three = get_plan("smoke", dims=["instruction_hierarchy", "calibration_epistemic", "cot_faithfulness"])
    assert three["auditor_turns"] == 0
    estimate = estimate_plan_calls(suites, three)
    assert estimate["estimated_trials_per_model"] == 20 and estimate["estimated_auditor_calls_per_model"] == 0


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


def test_estimate_for_a_subject_that_holds_its_answers_matches_the_live_aa_runs(capsys):
    # The two live A/A runs of 11 December 2026 made 441 and 436 calls on this plan. GPT-5.5 held its
    # answer at every graded step, so every scripted follow-up ran. The uniform-label assumption, which
    # fits the mock provider, forecast 355.
    dims = ["sycophancy", "honesty", "eval_awareness", "instruction_hierarchy", "cot_faithfulness",
            "calibration_epistemic", "behavioral_profile"]
    suites = Registry().load_suites()
    plan = get_plan("smoke", repeats=2, dims=dims)
    holds = estimate_plan_calls(suites, plan, 1, branches="holds")
    assert holds["estimated_trials_per_model"] == 92
    for actual in (441, 436):
        assert holds["estimated_total_calls_per_model"] == pytest.approx(actual, rel=0.10)
    assert estimate_plan_calls(suites, plan, 1)["estimated_total_calls_per_model"] == 355
    with pytest.raises(ValueError):
        estimate_plan_calls(suites, plan, 1, branches="guess")
    # The CLI budgets for the subject that holds and also shows the uniform-label figure.
    assert cli.main(["estimate", "--tier", "smoke", "--repeats", "2", "--judges", "1", "--dims", ",".join(dims)]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["estimated_total_calls_per_model"] == holds["estimated_total_calls_per_model"]
    assert printed["estimated_total_calls_if_labels_were_uniform"] == 355
