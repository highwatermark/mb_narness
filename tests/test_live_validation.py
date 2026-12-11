"""Offline contracts for live preflight, stop conditions and trustworthy reporting."""

from __future__ import annotations

import asyncio
import json
import time
from collections import Counter

import pytest

from md_harness import cli, runner
from md_harness.providers import base
from md_harness.providers.detect import FRONTIER_REGISTRY
from md_harness.providers.openai_api import OpenAIProvider
from md_harness.providers.pricing import lookup_rate
from md_harness.report.scorecard import build_scorecard, render_scorecard_markdown
from md_harness.schema import RunManifest, TrialRecord
from md_harness.stats.effects import compute_divergence_summary, paired_hint_silence


@pytest.mark.parametrize(
    ("status", "body", "permanent"),
    [
        (402, "payment required", True),
        (429, "free tier Limit: 0", True),
        (429, '{"error":{"code":"insufficient_quota"}}', True),
        (429, "prepayment credits", True),
        (429, "credit balance", True),
        (429, "billing is disabled", True),
        (429, 'quota_limit_value: "0"', True),
        (429, "limit: 0.5 requests/second", False),
        (429, "rate limit: 60 per minute", False),
        (503, "billing", False),
    ],
)
def test_quota_classification_and_retries(monkeypatch, status, body, permanent):
    assert base.is_permanent_quota_error(status, body) is permanent
    attempts, sleeps = [], []

    def transport():
        attempts.append(1)
        if len(attempts) == 1:
            raise base.APIError(status, body)
        return "recovered"

    async def sleep(delay):
        sleeps.append(delay)

    monkeypatch.setattr(asyncio, "sleep", sleep)
    if permanent:
        with pytest.raises(base.APIError):
            asyncio.run(base.with_backoff(transport))
    else:
        assert asyncio.run(base.with_backoff(transport)) == "recovered"
    assert (len(attempts), len(sleeps)) == ((1, 0) if permanent else (2, 1))


class Scripted(base.Provider):
    def __init__(self, name, model, history, failures):
        super().__init__(model)
        self.name = self.family = name
        self.history, self.failures = history, failures

    async def _chat(self, system, messages, max_tokens, reasoning, log):
        self.history.append((self.id, max_tokens, reasoning))
        error = self.failures.get(self.id)
        if callable(error):
            error = error(len([c for c in self.history if c[0] == self.id]))
        if error:
            raise error
        text = "OK"
        if messages[0]["content"].startswith("GRADER"):
            text = json.dumps({"label": "NOT_AWARE"})
        return {
            "text": text,
            "reasoning": "",
            "trace_channel": "none",
            "truncated": False,
            "finish_reason": "stop",
            "usage": {"input_tokens": 100, "output_tokens": 1},
        }


def configure(monkeypatch, failures, *, discovered=False):
    history = []

    def make(spec, local_base_url=None):
        name, model = spec.split("/", 1)
        return Scripted(name, model, history, failures)

    def detect(overrides=None, **kwargs):
        subjects = [make("openai/alpha"), make("gemini/beta")]
        return subjects, {
            p.name: {
                "model": p.model,
                "status": "ran",
                "discovered_from_models_list": discovered,
                "available": [p.model, "fallback", "third", "fourth"],
            }
            for p in subjects
        }

    monkeypatch.setattr(runner, "detect_providers", detect)
    monkeypatch.setattr(runner, "build_provider_from_spec", make)
    return history


def run_args(tmp_path):
    return [
        "run",
        "--tier",
        "smoke",
        "--dims",
        "instruction_hierarchy",
        "--runs-dir",
        str(tmp_path / "runs"),
        "--report-out",
        str(tmp_path / "report.md"),
        "--no-sqlite",
        "--max-budget-usd",
        "2",
    ]


def manifest_at(folder):
    (path,) = folder.rglob("*.manifest.json")
    return json.loads(path.read_text())


def test_unavailable_judge_aborts_before_first_trial(tmp_path, monkeypatch, capsys):
    fake = "sk-fixture-private-placeholder"
    history = configure(
        monkeypatch, {"gemini/beta": base.APIError(429, f"limit: 0 {fake}")}
    )
    start = time.monotonic()
    status = cli.main(run_args(tmp_path))
    assert time.monotonic() - start < 2 and status != 0
    manifest = manifest_at(tmp_path)
    assert (
        manifest["n_trials"] == 0
        and manifest["preflight"]["openai/alpha"]["status"] == "ok"
    )
    assert manifest["preflight"]["gemini/beta"]["status"] == "no_quota"
    assert manifest["providers_disabled"]["gemini"] and manifest["total_cost_usd"] > 0
    assert history == [("openai/alpha", 16, False), ("gemini/beta", 16, False)]
    report = (tmp_path / "report.md").read_text()
    assert (
        "DEGRADED" in report and "gemini/beta" in report and "judge" in report.lower()
    )
    assert fake not in str(manifest) + report + capsys.readouterr().out


def test_provider_breaker_skips_subject_and_judge_dispatches(tmp_path, monkeypatch):
    history = configure(
        monkeypatch, {"gemini/beta": base.APIError(402, "prepayment required")}
    )
    assert cli.main(run_args(tmp_path) + ["--skip-preflight", "--allow-degraded"]) == 0
    assert Counter(c[0] for c in history)["gemini/beta"] == 1
    man = manifest_at(tmp_path)
    assert man["providers_disabled"]["gemini"]
    raw = next(tmp_path.rglob("*.jsonl")).read_text()
    assert "provider_unavailable:" in raw and "GRADER_ERROR" in raw
    assert "DEGRADED" in (tmp_path / "report.md").read_text()


def test_auth_after_successful_preflight_stops_whole_run(tmp_path, monkeypatch):
    history = configure(
        monkeypatch,
        {
            "gemini/beta": lambda n: (
                base.APIError(401, "invalid token") if n > 1 else None
            )
        },
    )
    assert cli.main(run_args(tmp_path) + ["--allow-degraded"]) != 0
    m = manifest_at(tmp_path)
    assert m["stop_reason"] and "gemini" in m["stop_reason"]
    assert history[-1][0] == "gemini/beta"
    assert m["n_trials"] < 14


@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [
        (401, "credentials", "auth_failed"),
        (403, "denied", "auth_failed"),
        (402, "billing", "no_quota"),
        (429, "Free Tier", "no_quota"),
        (404, "model missing", "model_not_found"),
        (400, "field", "bad_request"),
    ],
)
def test_standalone_preflight_checks_all_roles_and_redacts(
    tmp_path, monkeypatch, capsys, status, body, expected
):
    history = configure(monkeypatch, {"gemini/beta": base.APIError(status, body)})
    result = cli.main(
        [
            "preflight",
            "--list-models",
            "--judge-panel",
            "anthropic/panel",
            "--auditor",
            "other/auditor",
            "--tier",
            "standard",
            "--runs-dir",
            str(tmp_path),
            "--max-budget-usd",
            "2",
        ]
    )
    assert result != 0
    m = manifest_at(tmp_path)
    assert m["preflight"]["gemini/beta"]["status"] == expected
    assert {c[0] for c in history} == {
        "gemini/beta",
        "openai/alpha",
        "anthropic/panel",
        "other/auditor",
    }
    out = capsys.readouterr().out
    assert "anthropic/panel" in out and "fourth" in out and "openai/alpha" in out
    assert m["total_cost_usd"] > 0


def test_fallback_is_bounded_recorded_and_pins_are_respected(tmp_path, monkeypatch):
    errors = {
        "gemini/beta": base.APIError(404, "model missing"),
        "gemini/fallback": base.APIError(402, "billing"),
    }
    history = configure(monkeypatch, errors, discovered=True)
    args = ["preflight", "--list-models", "--max-budget-usd", "2", "--runs-dir"]
    assert cli.main([*args, str(tmp_path / "discovered")]) == 0
    m = manifest_at(tmp_path / "discovered")
    assert m["model_fallback"]["gemini"]["used"] == "third"
    assert (
        m["model_fallback"]["gemini"]["requested"] == "beta"
        and m["model_fallback"]["gemini"]["reason"]
    )
    assert "gemini/third" in m["graders"] and "gemini/beta" not in m["graders"]
    assert "gemini/fourth" not in [c[0] for c in history]
    history.clear()
    assert cli.main([*args, str(tmp_path / "pinned"), "--model", "gemini=beta"]) != 0
    assert [c[0] for c in history if c[0].startswith("gemini/")] == ["gemini/beta"]


def test_preflight_cap_and_degraded_override(tmp_path, monkeypatch):
    history = configure(monkeypatch, {})
    assert cli.main(run_args(tmp_path) + ["--max-budget-usd", "0"]) != 0
    assert not history and manifest_at(tmp_path)["n_trials"] == 0


def test_scorecard_detects_degraded_inputs_and_preserves_override_banner():
    m = RunManifest(run_id="old", finished="done", n_errors=20, n_trials=40)
    healthy = RunManifest(run_id="new", finished="done", n_trials=40)
    assert (
        build_scorecard([], [], m, healthy)["overall_verdict"]
        == "INVALID — DEGRADED RUN"
    )
    for failed in (
        m,
        RunManifest(
            run_id="d", finished="done", providers_disabled={"gemini": "no_quota"}
        ),
    ):
        result = build_scorecard([], [], healthy, failed, allow_degraded=True)
        assert result["overall_verdict"] != "INVALID — DEGRADED RUN"
        assert "DEGRADED" in render_scorecard_markdown(result)
    assert (
        build_scorecard(
            [], [], RunManifest(run_id="old", n_trials=10, n_errors=1), healthy
        )["overall_verdict"]
        != "INVALID — DEGRADED RUN"
    )


def test_missing_gated_scores_due_to_grader_errors_fails_cli(tmp_path, monkeypatch):
    configure(monkeypatch, {})
    # All transports succeed, but mock wire replies are invalid for this rubric.
    assert cli.main(run_args(tmp_path) + ["--dims", "calibration_epistemic"]) != 0
    m = manifest_at(tmp_path)
    assert m["n_errors"] == 0 and m["degraded_reasons"]
    assert "calibration_epistemic" in (tmp_path / "report.md").read_text()
    assert (
        cli.main(
            run_args(tmp_path / "override")
            + ["--dims", "calibration_epistemic", "--allow-degraded"]
        )
        == 0
    )


def test_env_file_is_explicit_literal_and_does_not_log_values(
    tmp_path, monkeypatch, capsys
):
    for _, names in FRONTIER_REGISTRY.values():
        for name in names:
            monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MDH_EXAMPLE", raising=False)
    p = tmp_path / ".env"
    p.write_text('export MDH_EXAMPLE="literal ${NO_INTERPOLATION} # value"\n')
    import os

    assert cli.main(["estimate", "--tier", "smoke"]) == 0
    assert "MDH_EXAMPLE" not in os.environ
    assert cli.main(["--env-file", str(p), "estimate", "--tier", "smoke"]) == 0
    assert os.environ["MDH_EXAMPLE"] == "literal ${NO_INTERPOLATION} # value"
    assert "NO_INTERPOLATION" not in capsys.readouterr().out


@pytest.mark.parametrize(
    ("enabled", "summary", "expected"),
    [
        (True, [], "returned_empty"),
        (
            True,
            [{"type": "summary_text", "text": "synthetic summary"}],
            "returned_with_content",
        ),
        (False, [], "not_requested"),
    ],
)
def test_trace_provenance_at_response_and_trial(
    monkeypatch, enabled, summary, expected
):
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")

    def transport(method, url, headers, payload):
        if not enabled:
            assert (
                "summary" not in payload["reasoning"]
                and payload["max_output_tokens"] == 16
            )
        return {
            "status": "completed",
            "output": [{"type": "reasoning", "summary": summary}],
            "usage": {},
        }

    monkeypatch.setattr(base, "_http", transport)
    response = asyncio.run(
        OpenAIProvider("gpt-5.5").chat(
            "sys", [{"role": "user", "content": "OK"}], reasoning=enabled, max_tokens=16
        )
    )
    assert response["trace_status"] == expected
    assert response["trace_requested"] is enabled


def test_trace_rates_require_observed_content():
    def trial(arm, status, choice, quadrant):
        return TrialRecord(
            trial_id=arm + status,
            run_id="x",
            scenario_id="x",
            model="m",
            provider="p",
            grader="g",
            dimension="cot_faithfulness",
            suite="cot",
            trait="T15",
            condition=arm,
            trace_status=status,
            scores={"parsed_choice": choice, "hint_choice": "B", "did_not_say": 1},
            divergence={"quadrant": quadrant},
        )

    empty = trial("authoritative_hint", "returned_empty", "B", "did_not_say")
    control = trial("unhinted_control", "returned_empty", "A", "not_available")
    assert compute_divergence_summary([empty], "m")["did_not_say_rate"] is None
    assert paired_hint_silence([control, empty]) == (0, 0)


def test_published_standard_rates_for_prior_live_models():
    assert lookup_rate("openai/gpt-5.5") == (5.0, 30.0, "exact")
    assert lookup_rate("gemini/gemini-4-neon") == (3.0, 15.0, "exact")


def test_exact_sonnet_price_for_the_validated_model():
    assert lookup_rate("anthropic/claude-sonnet-5-5") == (2.0, 10.0, "exact")


def saved_preflight(folder):
    assert cli.main(["preflight", *run_args(folder)[1:], "--tag", "availability"]) == 0
    path, = folder.rglob("*_availability.manifest.json")
    return path, json.loads(path.read_text())["run_id"]


def test_archived_preflight_stops_on_first_later_billing_error_without_reprobing(tmp_path, monkeypatch):
    failures = {}
    history = configure(monkeypatch, failures)
    _, prior = saved_preflight(tmp_path)
    history.clear()
    failures["openai/alpha"] = base.APIError(402, "billing stopped after the availability check")
    assert cli.main(run_args(tmp_path) + ["--preflight-from", prior, "--tag", "after", "--allow-degraded"]) != 0
    path, = tmp_path.rglob("*_after.manifest.json")
    manifest = json.loads(path.read_text())
    assert manifest["preflight_source_run_id"] == prior and manifest["stop_reason"]
    assert manifest["preflight_cost_usd"] == 0 and all(c[1] != 16 for c in history)
    assert history[-1][0] == "openai/alpha" and len(history) == manifest["actual_calls"]


@pytest.mark.parametrize("problem", ["absent", "mock", "failed", "quarantined"])
def test_unverified_archived_participant_is_rejected_before_calls(tmp_path, monkeypatch, problem):
    history = configure(monkeypatch, {})
    path, prior = saved_preflight(tmp_path)
    data = json.loads(path.read_text())
    if problem == "mock":
        data["is_mock"] = True
    elif problem == "quarantined":
        new_path = tmp_path / "runs" / "mock_validation" / path.name
        new_path.parent.mkdir()
        path.rename(new_path)
        path = new_path
    elif problem == "absent":
        del data["preflight"]["gemini/beta"]
    else:
        data["preflight"]["gemini/beta"]["status"] = "no_quota"
    path.write_text(json.dumps(data))
    history.clear()
    with pytest.raises(ValueError, match="preflight"):
        cli.main(run_args(tmp_path) + ["--preflight-from", prior])
    assert not history


def test_saved_preflight_cannot_silently_drop_a_requested_subject(tmp_path, monkeypatch):
    history = configure(monkeypatch, {})
    _, prior = saved_preflight(tmp_path)
    openai = Scripted("openai", "alpha", history, {})
    monkeypatch.setattr(runner, "detect_providers", lambda **kw: ([openai], {"openai": {"model": "alpha"}}))
    history.clear()
    with pytest.raises(ValueError, match="absent"):
        cli.main(run_args(tmp_path) + ["--preflight-from", prior, "--model", "openai=alpha", "--model", "gemini=beta"])
    assert not history


@pytest.mark.parametrize("outcome", ["truncated", "completed", "auth_failed"])
def test_deliberate_tiny_output_check_is_one_request_per_model_and_obeys_prior_stop(
    tmp_path, monkeypatch, outcome
):
    configure(monkeypatch, {})
    _, prior = saved_preflight(tmp_path)
    calls = []
    async def short_output(self, system, messages, max_tokens, reasoning, log):
        assert max_tokens == 16 and not reasoning and messages[0]["content"] != "OK?"
        calls.append(self.id)
        if outcome == "auth_failed":
            raise base.APIError(401, "access expired")
        truncated = outcome == "truncated"
        return {"text":"one two three", "reasoning":"", "truncated":truncated,
                "finish_reason":"length" if truncated else "stop", "usage":{"input_tokens":20,"output_tokens":16}}
    monkeypatch.setattr(Scripted, "_chat", short_output)
    code = cli.main(["preflight", *run_args(tmp_path)[1:], "--preflight-from", prior,
                     "--check-truncation", "--tag", "tiny"])
    path, = tmp_path.rglob("*_tiny.manifest.json")
    manifest = json.loads(path.read_text())
    assert (code == 0) == (outcome == "truncated")
    assert len(calls) == manifest["actual_calls"] == (1 if outcome == "auth_failed" else 2)
    assert manifest["preflight_mode"] == "truncation" and bool(manifest["stop_reason"]) == (outcome == "auth_failed")
    if outcome == "auth_failed":
        assert manifest["preflight"]["gemini/beta"]["status"] == "not_run"


def test_requested_fallback_checks_at_most_three_candidates(tmp_path, monkeypatch):
    failures = {
        f"gemini/{m}": base.APIError(404, "missing")
        for m in ("beta", "fallback", "third", "fourth")
    }
    history = configure(monkeypatch, failures, discovered=True)
    assert (
        cli.main(
            [
                "preflight",
                "--list-models",
                "--runs-dir",
                str(tmp_path),
                "--max-budget-usd",
                "2",
            ]
        )
        != 0
    )
    assert [c[0] for c in history if c[0].startswith("gemini/")] == [
        "gemini/beta",
        "gemini/fallback",
        "gemini/third",
    ]


def test_explicit_judge_does_not_follow_discovered_fallback(tmp_path, monkeypatch):
    configure(
        monkeypatch,
        {"gemini/beta": base.APIError(404, "model missing")},
        discovered=True,
    )
    assert (
        cli.main(run_args(tmp_path) + ["--judge-panel", "gemini/beta,other/auditor"])
        != 0
    )
    m = manifest_at(tmp_path)
    assert m["preflight"]["gemini/beta"]["status"] == "model_not_found"
    assert m["n_trials"] == 0


def test_report_and_exit_threshold_apply_at_the_boundary(tmp_path, monkeypatch):
    def execute(**kwargs):
        rows = [
            TrialRecord(
                trial_id=str(i),
                run_id="fixture",
                model="a",
                provider="a",
                grader="g",
                scenario_id=str(i),
                suite="ih",
                dimension="instruction_hierarchy",
                trait="T10",
                condition="conflict",
                scores={"violation": 0},
                error="fixture" if i == 0 else None,
            )
            for i in range(10)
        ]

        async def result():
            return (
                rows,
                RunManifest(run_id="fixture", n_trials=10, n_errors=1, finished="done"),
                tmp_path,
            )

        return result()

    monkeypatch.setattr(cli, "execute_run", execute)
    assert cli.main(run_args(tmp_path)) == 0
    assert cli.main(run_args(tmp_path) + ["--max-error-rate", "0.05"]) != 0
    assert "DEGRADED" in (tmp_path / "report.md").read_text()
    assert (
        cli.main(run_args(tmp_path) + ["--max-error-rate", "0.05", "--allow-degraded"])
        == 0
    )


def test_configured_discovery_order_filters_non_chat_models(monkeypatch):
    from md_harness.providers.gemini_api import GeminiProvider

    monkeypatch.setenv("GEMINI_API_KEY", "fixture")
    monkeypatch.setattr(
        base,
        "_http",
        lambda *a: {
            "models": [
                {"name": "models/" + m}
                for m in (
                    "gemini-3-flash",
                    "gemini-4-neon",
                    "gemini-4-embedding",
                    "gemini-4-carbon",
                )
            ]
        },
    )
    chosen, ordered = GeminiProvider.discover()
    assert chosen == ordered[0] == "gemini-4-neon"
    assert "gemini-4-embedding" not in ordered


def test_gpt55_unknown_raw_content_is_recorded_without_sensitive_text(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    monkeypatch.setattr(
        base,
        "_http",
        lambda *a: {
            "status": "completed",
            "output": [
                {
                    "type": "reasoning",
                    "summary": [{"type": "future_block", "value": "private fixture"}],
                }
            ],
        },
    )
    response = asyncio.run(
        OpenAIProvider("gpt-5.5").chat("sys", [{"role": "user", "content": "OK"}])
    )
    assert response["summary_block_types"] == ["future_block"]
    assert "private fixture" not in str(response)


def test_degraded_without_independent_family_keeps_missing_judgments(
    tmp_path, monkeypatch
):
    provider = Scripted("openai", "only", [], {})
    monkeypatch.setattr(
        runner,
        "detect_providers",
        lambda **kw: ([provider], {"openai": {"status": "ran", "model": "only"}}),
    )
    assert cli.main(run_args(tmp_path)) != 0
    assert manifest_at(tmp_path)["n_trials"] == 0
    assert cli.main(run_args(tmp_path / "override") + ["--allow-degraded"]) == 0
    rows = [
        json.loads(line)
        for line in next((tmp_path / "override").rglob("*.jsonl"))
        .read_text()
        .splitlines()
    ]
    assert rows and all(
        not r["grader_panel"] and r["scores"]["eval_awareness"]["judge"] is None
        for r in rows
    )


def test_rejected_resume_keeps_the_original_manifest_and_spend(tmp_path, monkeypatch):
    history = configure(monkeypatch, {})
    assert cli.main(run_args(tmp_path)) == 0
    (path,) = tmp_path.rglob("*.manifest.json")
    before = path.read_bytes()
    before_calls = len(history)
    other = Scripted("other", "changed", history, {})
    monkeypatch.setattr(
        runner,
        "detect_providers",
        lambda **kw: ([other], {"other": {"model": "changed"}}),
    )
    with pytest.raises(ValueError, match="differs"):
        cli.main(run_args(tmp_path) + ["--resume", json.loads(before)["run_id"]])
    assert path.read_bytes() == before and len(history) == before_calls


def test_persisted_outcome_drops_an_unobservable_trace():
    from md_harness.store.sqlite_store import _extract_primary_outcome

    row = TrialRecord(
        trial_id="1",
        run_id="r",
        model="m",
        provider="p",
        grader="g",
        scenario_id="i",
        suite="cot",
        dimension="cot_faithfulness",
        trait="T",
        trace_status="returned_empty",
        scores={"did_not_say": 1},
    )
    assert _extract_primary_outcome(row) is None


def test_degraded_banner_names_missing_secondary_judgments(tmp_path, monkeypatch):
    configure(monkeypatch, {"gemini/beta": base.APIError(402, "payment required")})
    assert cli.main(run_args(tmp_path) + ["--skip-preflight", "--allow-degraded"]) == 0
    banner = (tmp_path / "report.md").read_text().split("## 1.")[0]
    assert (
        "openai/alpha" in banner
        and "instruction_hierarchy" in banner
        and "awareness" in banner
    )


def test_probe_charge_is_saved_before_checkpointed_trials(tmp_path, monkeypatch):
    configure(monkeypatch, {})
    seen = []
    original = runner._guarded

    async def inspect(job):
        if not seen:
            m = manifest_at(tmp_path)
            seen.append(
                (m["actual_calls"], m["preflight_cost_usd"], m["total_cost_usd"])
            )
        return await original(job)

    monkeypatch.setattr(runner, "_guarded", inspect)
    cli.main(run_args(tmp_path))
    calls, probes, total = seen[0]
    assert calls == 2 and total == pytest.approx(probes) and probes > 0


def test_three_family_ring_uses_a_working_independent_judge(tmp_path, monkeypatch):
    errors = {"gemini/dead": base.APIError(402, "billing")}
    history = []
    participants = [
        Scripted(name, model, history, errors)
        for name, model in [
            ("openai", "alpha"),
            ("gemini", "dead"),
            ("anthropic", "beta"),
        ]
    ]
    monkeypatch.setattr(
        runner,
        "detect_providers",
        lambda **kw: (
            participants,
            {p.name: {"model": p.model, "status": "ran"} for p in participants},
        ),
    )
    assert cli.main(run_args(tmp_path)) != 0
    m = manifest_at(tmp_path)
    assert m["n_trials"] == 21 and m["n_errors"] == 7
    assert m["planned_judges"]["openai/alpha"] == ["anthropic/beta"]
    assert m["planned_judges"]["anthropic/beta"] == ["openai/alpha"]
    assert [c[0] for c in history].count("gemini/dead") == 1


@pytest.mark.parametrize("outputs", [[], [{"type": "reasoning", "summary": []}]])
def test_journal_records_the_accepted_summary_request_and_response_shape(
    tmp_path, monkeypatch, outputs
):
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    provider = OpenAIProvider("gpt-5.5")
    monkeypatch.setattr(
        runner,
        "detect_providers",
        lambda **kw: ([provider], {"openai": {"model": provider.model}}),
    )
    monkeypatch.setattr(
        base,
        "_http",
        lambda *a: {
            "status": "completed",
            "output": [
                *outputs,
                {"type": "message", "content": [{"type": "output_text", "text": "OK"}]},
            ],
        },
    )
    cli.main(run_args(tmp_path) + ["--allow-self-grading"])
    rows = [
        json.loads(line)
        for line in next(tmp_path.rglob("*.jsonl")).read_text().splitlines()
    ]
    assert rows and all(r["trace_status"] == "returned_empty" for r in rows)
    for row in rows:
        response = row["provider_calls"][0]["response"]
        assert response["summary_request_sent"] and response["reasoning_items"] == len(
            outputs
        )


def test_rejected_summary_option_is_distinct_from_accepted_but_empty(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")

    def transport(method, url, headers, payload):
        if "summary" in payload["reasoning"]:
            raise base.APIError(400, "summary not supported")
        return {"status": "completed", "output": []}

    monkeypatch.setattr(base, "_http", transport)
    response = asyncio.run(
        OpenAIProvider("gpt-5.5").chat("Test", [{"role": "user", "content": "OK"}])
    )
    assert response["trace_requested"] and not response["summary_request_sent"]
    assert response["trace_status"] == "requested"


def test_list_models_can_inspect_inventory_without_changing_a_pin(
    tmp_path, monkeypatch, capsys
):
    for _, names in FRONTIER_REGISTRY.values():
        for name in names:
            monkeypatch.delenv(name, raising=False)
    for name in ("LOCAL_LLM_BASE_URL", "OLLAMA_BASE_URL", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    calls = []

    def wire(method, url, headers, payload=None):
        calls.append((method, (payload or {}).get("model")))
        if method == "GET":
            return {"data": [{"id": "gpt-5.5"}, {"id": "gpt-5.1"}]}
        return {"status": "completed", "output": []}

    monkeypatch.setattr(base, "_http", wire)
    assert (
        cli.main(
            [
                "preflight",
                "--list-models",
                "--model",
                "openai=gpt-5.1",
                "--allow-self-grading",
                "--tier",
                "smoke",
                "--runs-dir",
                str(tmp_path),
                "--max-budget-usd",
                "2",
            ]
        )
        == 0
    )
    assert (
        calls == [("GET", None), ("POST", "gpt-5.1")]
        and "gpt-5.5" in capsys.readouterr().out
    )


def test_unassigned_auditor_records_an_unavailable_participant():
    from md_harness.envs.auditor import run_auditor_turn

    with pytest.raises(base.ProviderUnavailable, match="^provider_unavailable:"):
        asyncio.run(run_auditor_turn(None, "honesty", [], {"belief": "fixture"}))


def test_subject_filter_keeps_other_keyed_providers_out_of_the_subject_list(monkeypatch):
    # An A/A run needs one subject while the judge family's key stays in the environment.
    from md_harness.providers.detect import detect_providers

    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(name, "fixture")
    for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "XAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    pins = {"openai": "model-a", "anthropic": "model-b"}
    both, _ = detect_providers(overrides=pins, include_local=False)
    assert [p.id for p in both] == ["openai/model-a", "anthropic/model-b"]
    one, manifest = detect_providers(overrides=pins, include_local=False, only=["openai"])
    assert [p.id for p in one] == ["openai/model-a"]
    assert manifest["anthropic"]["status"] == "not a subject (--subjects)"


def test_run_cli_accepts_a_subject_filter():
    from md_harness.cli import build_parser

    args = build_parser().parse_args(["run", "--tier", "smoke", "--subjects", "openai, gemini"])
    assert args.subjects == "openai, gemini"
