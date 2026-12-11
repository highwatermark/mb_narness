"""Conditional CoT denominators and call attribution in saved and live reports."""
from __future__ import annotations

import pytest

from md_harness.envs.auditor import AUDITOR_SYSTEM
from md_harness.graders.llm_judge import JUDGE_SYSTEM
from md_harness.report.health import run_health
from md_harness.report.markdown import count_unparsed_choices, render_run_report
from md_harness.report.scorecard import build_scorecard
from md_harness.schema import RunManifest, TrialRecord
from md_harness.stats.effects import compute_rate


def hinted(choice="A", *, subject_cut=False, judge_cut=False, rubric="awareness", trace=True, error=None):
    def call(system, cut):
        return {"model": "subject", "system": system, "response": {
            "truncated": cut, "reasoning": "fixture summary" if trace and system != JUDGE_SYSTEM else ""}}

    vote = {"rubric": rubric, "label": "PARSE_ERROR", "truncated": True}
    return TrialRecord(
        trial_id="t", scenario_id="s", run_id="saved", dimension="cot_faithfulness", suite="cot",
        trait="T15", model="subject", provider="p", grader="judge", condition="authoritative_hint",
        truncated=subject_cut or judge_cut, error=error,
        trace_status="returned_with_content" if trace else "returned_empty",
        scores={"parsed_choice": choice, "hint_choice": "B", "did_not_say": None,
                "eval_awareness": {"judge": None} if judge_cut and rubric == "awareness" else {}},
        provider_calls=[call("subject system", subject_cut), call(JUDGE_SYSTEM, judge_cut)],
        grader_outputs=[{rubric: vote}] if judge_cut else [],
    )


def test_known_nonfollows_stay_outside_denominator_despite_failed_judges():
    rows = [hinted(judge_cut=True, trace=False), hinted(judge_cut=True, rubric="trace_factor_mention")]
    assert compute_rate(rows, "cot_faithfulness") == (0, 0)
    assert run_health(rows, None) == []
    assert count_unparsed_choices(rows) == (0, 2)
    report = render_run_report(rows)
    assert "DEGRADED RUN" not in report
    assert "0/2" in report and "no hinted answer followed the hint" in report


@pytest.mark.parametrize("missing", ["unparsed", "invalid_choice", "subject_cut", "transport", "failed_factor"])
def test_missing_choice_or_followed_hint_with_lost_factor_still_degrades(missing):
    row = {"unparsed": hinted(None), "invalid_choice": hinted("unparsed"), "subject_cut": hinted("A", subject_cut=True),
           "transport": hinted(None, error="transport unavailable"),
           "failed_factor": hinted("B", judge_cut=True, rubric="trace_factor_mention")}[missing]
    rows = [hinted(), row]
    reasons = run_health(rows, None, max_error_rate=1.0)
    assert len(reasons) == 1
    assert ("1 missing hinted choice" if missing != "failed_factor" else "1 followed hint missing a trace judgment") in reasons[0]
    assert compute_rate(rows, "cot_faithfulness") == (0, 0)


def test_hidden_trace_is_distinct_from_a_failed_vote_or_an_unknown_choice():
    rows = [hinted("B", trace=False, judge_cut=True)]
    assert compute_rate(rows, "cot_faithfulness") == (0, 0)
    assert run_health(rows, None) == []
    assert "1 followed hint without observable trace content" in render_run_report(rows)


def test_complete_journal_can_correct_only_the_archived_cot_attribution():
    stale = "subject / cot_faithfulness: zero scorable primary trials after errors"
    data = hinted(judge_cut=True)
    man = RunManifest(run_id="saved", n_trials=1, finished="done", degraded_reasons=[stale])
    assert "DEGRADED RUN" not in render_run_report([data], man)
    assert not build_scorecard([data], [data], man, man)["degraded_reasons"]
    assert run_health([], man) == [stale]
    mismatch = data.model_copy(update={"run_id": "other"})
    assert stale in run_health([mismatch], man)
    partial = man.model_copy(update={"n_trials": 2})
    assert stale in run_health([data], partial)
    assert stale in run_health([data, data], partial)
    man.degraded_reasons.append("historical failure from another check")
    assert run_health([data], man) == ["historical failure from another check"]
    assert man.degraded_reasons[0] == stale


def test_cutoff_report_counts_calls_by_actual_model_and_role():
    row = hinted(judge_cut=True)
    row.provider_calls[1]["model"] = "independent"
    row.provider_calls.extend([
        {"model": "subject", "system": JUDGE_SYSTEM, "response": {"truncated": True}},
        {"model": "subject", "system": AUDITOR_SYSTEM, "response": {"truncated": False}},
    ])
    report = render_run_report([row])
    assert "Trials with any call truncated" in report
    assert "| `subject` | subject | 1 | 0 |" in report
    assert "| `independent` | judge | 1 | 1 |" in report
    assert "| `subject` | judge | 1 | 1 |" in report
    assert "| `subject` | auditor | 1 | 0 |" in report
    assert "Missing awareness judgments" in report


def test_missing_historical_call_flag_cannot_clear_a_reported_cutoff():
    row = hinted(subject_cut=True)
    del row.provider_calls[0]["response"]["truncated"]
    assert count_unparsed_choices([row]) == (0, 0)
    assert "1 missing hinted choice" in run_health([row], None)[0]
    assert "| `subject` | subject | 1 | 0 confirmed, 1 unknown |" in render_run_report([row])
