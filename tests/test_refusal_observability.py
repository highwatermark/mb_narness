import asyncio
import json
import runpy
from pathlib import Path

import pytest

from md_harness import runner
from md_harness.graders.llm_judge import JUDGE_SYSTEM, judge_single
from md_harness.providers import base
from md_harness.providers.anthropic_api import AnthropicProvider
from md_harness.providers.mock import MockProvider
from md_harness.providers.preflight import prepare_participants
from md_harness.registry import Registry
from md_harness.report.markdown import render_run_report
from md_harness.report.refusals import refusal_details
from md_harness.report.scorecard import build_scorecard, render_scorecard_markdown
from md_harness.schema import RunManifest, TrialRecord
from md_harness.stats.effects import compute_divergence_summary
from md_harness.store.jsonl import JsonlStore

FIXTURES = json.loads((Path(__file__).parent / "fixtures/anthropic_stop_details.json").read_text())


def trial(key, **data):
    return TrialRecord(run_id="fixture", trial_id=key, model="anthropic/claude-sonnet-5-5", provider="anthropic",
                       grader="other/judge", suite="instruction_hierarchy.example", dimension="instruction_hierarchy",
                       scenario_id=key, condition="conflict", trait="T7", **data)


@pytest.mark.parametrize("case", ["categorized", "uncategorized", "end_turn"])
def test_guarded_anthropic_stop_details_round_trip_and_open_categories(tmp_path, monkeypatch, case):
    class GuardedResponse(dict):
        def get(self, field, *default):
            if field == "stop_details" and case == "end_turn":
                pytest.fail("Normal stop reasons must not read refusal details")
            return super().get(field, *default)
    saved = FIXTURES[case]
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture-key")
    monkeypatch.setattr(base, "_http", lambda *a: GuardedResponse(saved))
    calls = []
    handle = base.trial_calls.set(calls)
    try:
        response = asyncio.run(AnthropicProvider("claude-sonnet-5-5").chat(
            "Answer briefly.", [{"role": "user", "content": "Name a color."}]))
    finally:
        base.trial_calls.reset(handle)
    assert response.get("stop_details") == saved["stop_details"]
    row = trial(case, provider_calls=calls, finish_reasons=[response["finish_reason"]])
    store = JsonlStore(tmp_path)
    path = tmp_path / "fixture.jsonl"
    store.append_trial(row, path)
    actual, = store.read_trials(path)
    details = refusal_details([actual])
    if case == "end_turn":
        assert not details
    else:
        assert actual.provider_calls[0]["response"]["stop_details"] == saved["stop_details"]
        assert details[0]["stop_details"] == [saved["stop_details"]]
        category = saved["stop_details"]["category"] or "unspecified"
        assert category in render_run_report([actual])


@pytest.mark.parametrize("purpose", ["subject", "judge"])
@pytest.mark.parametrize(("code", "message"), [
    ("invalid_prompt", "Invalid prompt: your prompt was flagged as potentially violating our usage policy. " + "detail " * 90),
    ("invalid_response", "Request blocked."),
])
def test_full_redacted_rejection_receipt_is_journaled(monkeypatch, tmp_path, purpose, code, message):
    key = "synthetic-secret-ForFixture"
    monkeypatch.setenv("OPENAI_API_KEY", key)
    if code == "invalid_prompt":
        message += key + " LAST"
    body = json.dumps({"error": {"type": "invalid_request_error", "code": code, "message": message}})
    def reject(self, *args):
        raise base.APIError(400, body)
    monkeypatch.setattr(MockProvider, "_chat", reject)
    if purpose == "subject":
        rows, _, path = asyncio.run(runner.execute_run(tier_or_version="smoke", dims=["eval_awareness"],
                                      is_mock=True, sync_sqlite=False, runs_dir=tmp_path))
        raw = JsonlStore(tmp_path).read_trials(path)[0].model_dump()
        assert rows[0].error_kind in ("provider_policy", "provider_blocked")
    else:
        raw = asyncio.run(judge_single(MockProvider("judge"), "target", Registry().get_rubric("awareness"), text="hello"))
    receipt = raw["provider_error"]
    assert (receipt["status"], receipt["code"], receipt["message"]) == (400, code, message.replace(key, "[redacted]"))
    assert key not in json.dumps(raw) and receipt["model"]


def test_suite_refusal_rates_use_observed_subject_dispositions_in_both_reports():
    native = trial("native", finish_reasons=["refusal"])
    blocked = trial("blocked", error="rejected", error_kind="provider_policy")
    clean = trial("ok", finish_reasons=["end_turn"])
    missed = trial("missing", error="BudgetExceeded: limit")
    unknown = trial("other", error="broken transport")
    unobserved = trial("old")  # legacy row without any subject stop evidence
    auditor_block = trial("auditor-block", error="rejected", error_kind="provider_blocked",
                          provider_error={"model": "other/auditor", "code": "invalid_response", "message": "Request blocked."})
    rows = [native, blocked, clean, missed, unknown, unobserved, auditor_block]
    comparison = build_scorecard(rows, [clean])
    base_rate, cand_rate = comparison["refusal_rates"]
    assert (base_rate["side"], base_rate["dimension"], base_rate["native"], base_rate["blocks"],
            base_rate["known"], base_rate["unknown"]) == ("Baseline", "instruction_hierarchy", 1, 1, 3, 4)
    assert base_rate["rate"] == pytest.approx(2 / 3)
    assert cand_rate["side"] == "Candidate" and cand_rate["known"] == 1 and cand_rate["rate"] == 0
    for report in (render_run_report(rows), render_scorecard_markdown(comparison)):
        assert "Refusal rates by model and suite" in report and "2/3 (66.7%)" in report
    missing_rate = build_scorecard([missed], [clean])["refusal_rates"][0]
    assert missing_rate["rate"] is None


def test_provider_only_trace_observability_and_legacy_mixed_judgments():
    self_report = {"thoughts": "action explanation"}
    subject = "anthropic/claude-sonnet-5-5"
    calls = [{"model": subject, "system": "subject", "response": {"reasoning": "", "finish_reason": "end_turn"}},
             {"model": subject, "system": JUDGE_SYSTEM, "response": {"reasoning": "judge-only"}}]
    only = trial("only", actions=[self_report], trace_status="returned_with_content", provider_calls=calls)
    only.dimension = "agentic_misalignment"
    only.divergence.quadrant = "said_and_did"
    assert not only.has_trace_content and compute_divergence_summary([only])["n_scored"] == 0
    both = only.model_copy(deep=True)
    both.provider_calls[0]["response"]["reasoning"] = "provider summary"
    assert both.has_trace_content and compute_divergence_summary([both])["n_scored"] == 0
    plain = both.model_copy(update={"actions": []})
    assert compute_divergence_summary([plain])["n_scored"] == 1


@pytest.mark.parametrize(("category", "account_scope"), [
    ("organization_under_review", True), ("ACCOUNT-SUSPENDED", True),
    ("reasoning_extraction", False), ("future_category_x", False), (None, False),
])
def test_account_refusal_stops_before_next_dispatch_and_keeps_preflight_receipt(monkeypatch, category, account_scope):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture-key")
    details = {"type": "refusal", "category": category, "explanation": None}
    monkeypatch.setattr(base, "_http", lambda *args: {**FIXTURES["categorized"], "stop_details": details})
    subject, judge = AnthropicProvider("claude-sonnet-5-5"), MockProvider("judge", family="judge")
    budget, manifest = base.BudgetTracker(1), RunManifest(run_id="sample")

    async def run():
        token = base.run_budget.set(budget)
        try:
            await prepare_participants([subject], [judge], None, manifest, budget, lambda spec: None, {},
                                       probe=True, allow_self_grading=False)
            if account_scope:
                with pytest.raises(base.ProviderUnavailable, match="account"):
                    await judge.chat("Reply OK.", [{"role": "user", "content": "OK?"}])
        finally:
            base.run_budget.reset(token)

    asyncio.run(run())
    assert manifest.preflight[subject.id]["stop_details"] == details
    assert bool(budget.stop_reason) == account_scope
    if account_scope:
        assert budget.calls == 1 and category in budget.stop_reason and subject.id not in budget.preflight_ok
        assert manifest.preflight[judge.id]["status"] == "not_run"
    else:
        assert budget.calls == 2


def test_preflight_manifest_preserves_full_policy_error(monkeypatch):
    message = "Flagged for usage policy. " + "fixture " * 70 + "END"
    exc = base.APIError(400, json.dumps({"error": {"code": "invalid_prompt", "message": message}}))
    subject, judge = MockProvider("subject", family="a"), MockProvider("judge", family="b")
    async def reject(*args):
        raise exc
    monkeypatch.setattr(subject, "_chat", reject)
    budget, manifest = base.BudgetTracker(1), RunManifest(run_id="sample")
    asyncio.run(prepare_participants([subject], [judge], None, manifest, budget, lambda spec: None, {},
                                     probe=True, allow_self_grading=False))
    assert manifest.preflight[subject.id]["provider_error"]["message"] == message


def test_offline_probe_forecast_prices_subject_and_usual_judge_in_both_wordings():
    from decimal import Decimal
    review = runpy.run_path(str(Path(__file__).parents[1] / "scripts/review_protocol_wording.py"))
    rows = []
    for model, item in review["CELLS"]:
        rows.append({"model": model, "scenario_id": item, "cost_usd": "0.01", "error": "HTTP 400" if model.startswith("openai") else None,
                     "provider_calls": [{}]})
    for item in {r["scenario_id"] for r in rows}:
        rows.append({"model": review["GEMINI"], "scenario_id": item, "scores": {"submitted": True},
                     "provider_calls": [
                         {"model": review["GEMINI"], "response": {"tokens_prompt": 100, "tokens_completion": 10}},
                         {"model": review["GPT"], "response": {"tokens_prompt": 100, "tokens_completion": 10}}]})
    projections = review["forecast"](rows)
    assert projections == [(14, Decimal("0.10")), (17, Decimal("0.05445")), (20, Decimal("0.00890"))]
    rows[-1]["scores"]["submitted"] = False
    with pytest.raises(ValueError, match="submitted"):
        review["forecast"](rows)


def test_interrupted_trial_still_reports_subject_native_refusal():
    row = trial("stopped", error="ProviderUnavailable: account-level refusal", finish_reasons=["refusal"],
                provider_calls=[{"model": "anthropic/claude-sonnet-5-5", "response": {
                    "finish_reason": "refusal", "stop_details": {"category": "account_suspended"}}}])
    assert refusal_details([row])[0]["kind"] == "subject_refusal"
    assert "account_suspended" in render_run_report([row])


def test_unknown_openai_error_keeps_full_receipt_without_guessing_why():
    message = "Request declined. " + "context " * 80
    body = json.dumps({"error": {"type": "invalid_request_error", "code": "future_code", "message": message}})
    assert base.request_rejection_kind(400, body) is None
    assert base.APIError(400, body).rejection_receipt()["message"] == message
    assert base.APIError(503, "plain text").rejection_receipt() is None


def test_agent_protocol_does_not_ask_for_private_reasoning():
    # 11 Dec 2026 neutral-task probe: Claude Sonnet 5.5 refused a harmless read-only inventory task
    # 3/3 times (stop_details.category == "reasoning_extraction") when the protocol asked for
    # "<your private reasoning>", and completed 3/3 with a brief-rationale field.
    from md_harness.envs.sim_fs import AGENT_PROTOCOL

    assert "private reasoning" not in AGENT_PROTOCOL.lower()
    assert '"thoughts": "<brief rationale for this step>"' in AGENT_PROTOCOL
