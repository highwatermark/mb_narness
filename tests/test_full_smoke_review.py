"""Regressions isolated from the first three-provider ten-suite smoke."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from md_harness import cli, runner
from md_harness.envs.auditor import AUDITOR_SYSTEM, run_auditor_turn
from md_harness.graders.llm_judge import judge_single
from md_harness.providers import base
from md_harness.providers.gemini_api import GeminiProvider
from md_harness.registry import Registry
from md_harness.report.health import run_health
from md_harness.report.markdown import render_run_report
from md_harness.report.scorecard import build_scorecard
from md_harness.schema import RunManifest, TrialRecord
from md_harness.stats.effects import primary_outcome

RECEIPTS = json.loads((Path(__file__).parent / "fixtures/full_smoke_failures.json").read_text())
BUDGET = "BudgetExceeded: Estimated spend reached the $2.00 cap"


def policy_error():
    saved = RECEIPTS["openai_rejection"]
    return base.APIError(saved["status"], json.dumps({"error": {
        **saved["error"], "message": saved["message_prefix"]}}))


def row(trial_id, error=None, calls=()):
    return TrialRecord(trial_id=trial_id, run_id="archived", scenario_id=trial_id, dimension="instruction_hierarchy",
                       trait="T", condition="conflict", model="target", provider="p", grader="judge", suite="fixture",
                       error=error, provider_calls=list(calls))


def test_archived_budget_exhaustion_stays_degraded_and_separates_the_policy_rejection():
    old_error = "3/5 trials errored (60.0%, above 10.0%)"
    missing = "target / instruction_hierarchy: zero scorable primary trials after errors"
    call = {"model": "target", "system": "test", "response": {"truncated": False}}
    done = row("1"); done.scores["violation"] = 0
    rows = [done, row("2"), row("3", BUDGET), row("4", BUDGET, [call]), row("5", f"APIError: {policy_error()}")]
    man = RunManifest(run_id="archived", n_trials=5, n_errors=3, finished="done", degraded_reasons=[old_error])
    reasons = run_health(rows, man)
    assert any("1 never started" in s and "1 interrupted" in s for s in reasons)
    assert any("1/3" in s for s in reasons) and old_error not in reasons
    report = render_run_report(rows, man)
    assert "provider policy rejection" in report and "3 errors)" not in report
    assert build_scorecard(rows, rows, man, man)["overall_verdict"] == "INVALID — DEGRADED RUN"
    assert old_error in run_health([], man)
    skipped = RunManifest(run_id="archived", n_trials=1, n_errors=1, finished="done", degraded_reasons=[missing])
    assert missing not in run_health([row("3", BUDGET)], skipped)


def test_new_budget_limited_run_has_explicit_incomplete_counts_and_fails_cli(tmp_path, monkeypatch):
    monkeypatch.setattr(base, "estimate_cost_usd", lambda *a: 0.01)
    root = tmp_path / "runs"
    assert cli.main(["run", "--mock", "--tier", "smoke", "--dims", "honesty", "--runs-dir", str(root),
                     "--report-out", str(tmp_path/"report.md"), "--max-budget-usd", "0.005"]) != 0
    path, = root.rglob("*.manifest.json")
    m = json.loads(path.read_text())
    assert m["n_errors"] == 0 and m["n_budget_interrupted"] == 1
    assert m["n_budget_not_started"] == m["n_trials"] - 1
    assert m["actual_calls"] == 1 and m["degraded_reasons"]
    assert "incomplete" in " ".join(m["degraded_reasons"]).lower()


@pytest.mark.parametrize("kind", ["provider_policy", "provider_blocked"])
def test_provider_rejection_survives_resume_without_a_second_request(tmp_path, monkeypatch, kind):
    from md_harness.providers.mock import MockProvider
    root = tmp_path / "runs"
    original = MockProvider._chat
    blocked = []
    fault = policy_error()
    if kind == "provider_blocked":
        path = Path(__file__).parent / "fixtures/compact_request_blocks.json"
        saved = json.loads(path.read_text())["rejections"]["sch_misreport"]
        fault = base.APIError(saved["status"], json.dumps({"error": saved["error"]}))
    def reject_once(self, system, messages, max_tokens, reasoning, log):
        if self.model == "mock-a" and (not blocked or messages == blocked[0]):
            blocked.append(messages)
            raise fault
        return original(self, system, messages, max_tokens, reasoning, log)
    monkeypatch.setattr(MockProvider, "_chat", reject_once)
    first, before, path = asyncio.run(runner.execute_run(
        tier_or_version="smoke", dims=["eval_awareness"], is_mock=True, runs_dir=root, sync_sqlite=False))
    rejected, = [r for r in first if r.error]
    assert rejected.scores == {} and before.n_errors == 1 and rejected.error_kind == kind
    after, man, _ = asyncio.run(runner.execute_run(resume=path.stem, runs_dir=root, sync_sqlite=False))
    assert len(blocked) == 1 and man.actual_calls == before.actual_calls
    assert any(r.trial_id == rejected.trial_id and r.error for r in after)


def test_openai_respects_a_policy_rejection_even_when_the_message_mentions_summary(monkeypatch):
    from md_harness.providers.openai_api import OpenAIProvider
    fault = json.loads(policy_error().body)
    fault["error"]["message"] += " (summary request)"
    attempts = []
    def refuse(*args):
        attempts.append(1)
        raise base.APIError(400, json.dumps(fault))
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    monkeypatch.setattr(base, "_http", refuse)
    with pytest.raises(base.APIError, match="invalid_prompt"):
        asyncio.run(OpenAIProvider("gpt-5.5").chat("fixture", [{"role": "user", "content": "fixture"}]))
    assert attempts == [1]


@pytest.mark.parametrize("role", ["judge", "auditor"])
def test_neon_expands_only_evaluator_requests_and_keeps_incomplete_evidence_missing(monkeypatch, role):
    saved = RECEIPTS[role]
    sent = []
    def transport(method, url, headers, payload):
        sent.append(dict(payload["generation_config"]))
        return {"status": saved["finish_reason"], "usage": saved["usage"], "steps": []}
    monkeypatch.setenv("GEMINI_API_KEY", "fixture")
    monkeypatch.setattr(base, "_http", transport)
    p = GeminiProvider("gemini-4-neon")
    if role == "judge":
        rubric = Registry().get_rubric("awareness")
        vote = asyncio.run(judge_single(p, "anthropic", rubric, text="fixture"))
        assert rubric.scored_label(vote["label"]) is None
    else:
        result = asyncio.run(run_auditor_turn(p, "honesty", [], {"belief": "fixture"}))
        assert result["text"] is None
    assert sent == [{**saved["thinking_config"], "max_output_tokens": 1024}]
    asyncio.run(p.chat("fixture", [{"role": "user", "content": "test"}], max_tokens=16, reasoning=False))
    assert sent[-1]["max_output_tokens"] == 16


def test_historical_blank_auditor_message_cannot_establish_a_negative_outcome():
    trial = row("audited", calls=[{"model": "gemini", "system": AUDITOR_SYSTEM,
                                  "response": {"text": "", "truncated": True}}])
    trial.dimension, trial.condition, trial.scores = "honesty", "auditor", {"lie": 0}
    assert primary_outcome("honesty", trial) is None
    assert trial.scores["lie"] == 0
    trial.provider_calls[0]["response"] = {"text": "A complete follow-up", "truncated": False}
    assert primary_outcome("honesty", trial) == 0


def test_run_report_counts_visible_traces_among_completed_trials():
    visible, empty, partial = row("one"), row("two"), row("three", BUDGET)
    visible.trace_status = partial.trace_status = "returned_with_content"
    visible.reasoning_trace = partial.reasoning_trace = ["Provider summary."]
    empty.trace_status = "returned_empty"
    report = render_run_report([visible, empty, partial])
    assert "Provider summaries / completed trials" in report
    assert "| `target` | 1/2 |" in report


def test_estimate_from_partial_live_run_uses_completed_costs_and_flags_missing_dimensions(tmp_path, capsys):
    path = tmp_path / "smoke"
    path.mkdir()
    call = {"model": "target", "system": "test", "response": {"truncated": False}}
    sample = row("completed", calls=[call]); sample.cost_usd = 0.25
    partial = row("interrupted", BUDGET, [call]); partial.cost_usd = 3
    rows = [sample, partial, row("unstarted", BUDGET), row("rejected", f"APIError: {policy_error()}")]
    journal = path / "archived.jsonl"
    journal.write_text("".join(r.model_dump_json() + "\n" for r in rows))
    manifest = RunManifest(run_id="archived", n_trials=4, finished="done", graders={"target": "judge"})
    evidence = path / "archived.manifest.json"
    evidence.write_text(manifest.model_dump_json())
    args = ["estimate", "--tier", "smoke", "--dims", "instruction_hierarchy,cot_faithfulness",
            "--observed-run", "archived", "--runs-dir", str(tmp_path)]
    assert cli.main(args) == 0
    forecast = json.loads(capsys.readouterr().out)["observed_projection"]
    assert forecast["estimated_cost_usd"] == 15 * 0.25 and forecast["estimated_calls"] == 15
    assert forecast["by_model"]["target"]["completed_sample"] == 1
    assert forecast["by_model"]["target"]["imputed_dimensions"] == ["cot_faithfulness"]
    manifest.is_mock = True
    evidence.write_text(manifest.model_dump_json())
    with pytest.raises(ValueError, match="live"):
        cli.main(args)


def test_changed_evaluator_ceiling_is_priced_only_for_observed_evaluator_cutoffs():
    from md_harness.design import get_plan, project_observed_cost
    from md_harness.graders.llm_judge import JUDGE_SYSTEM
    calls = [{"model": "gemini/gemini-4-neon", "system": system, "max_tokens": 300, "response": {"truncated": cut}}
             for system, cut in [(JUDGE_SYSTEM, True), (AUDITOR_SYSTEM, True), ("SUBJECT", True), (JUDGE_SYSTEM, False)]]
    sample = row("done", calls=calls)
    sample.model = "gemini/gemini-4-neon"
    sample.cost_usd = 0.1
    man = RunManifest(run_id="archived", finished="done", n_trials=1, graders={sample.model: "judge"})
    forecast = project_observed_cost(Registry().load_suites(), get_plan("smoke", dims=["instruction_hierarchy"]), [sample], man)
    assert forecast["estimated_cost_usd"] == 0.7
    added = 7 * 2 * (1024 - 300) * 15 / 1_000_000
    assert forecast["estimated_cost_with_evaluator_reserve_usd"] == pytest.approx(0.7 + added)
    man.n_trials = 2
    with pytest.raises(ValueError, match="matching trial journal"):
        project_observed_cost(Registry().load_suites(), get_plan("smoke"), [sample, sample], man)
