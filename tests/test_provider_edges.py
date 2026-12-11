"""Offline request, billing, provenance and fallback contracts for the five adapters."""
from __future__ import annotations

import asyncio
import json
from copy import deepcopy
from pathlib import Path

import pytest

from md_harness.graders.llm_judge import judge_single
from md_harness.providers import base
from md_harness.providers.anthropic_api import AnthropicProvider
from md_harness.providers.detect import assign_grader_panels, build_provider_from_spec
from md_harness.providers.gemini_api import GeminiProvider
from md_harness.providers.mock import MockProvider
from md_harness.providers.openai_api import OpenAIProvider
from md_harness.providers.openai_compat import (
    OpenAICompatProvider,
    infer_open_family,
    split_think_tags,
)
from md_harness.providers.pricing import extract_tokens
from md_harness.providers.replay import ReplayProvider
from md_harness.providers.xai_api import XAIProvider
from md_harness.registry import Registry

USER = [{"role": "user", "content": "First question"}]


@pytest.mark.parametrize("case", ["gemini_empty", "gemini_partial", "claude_partial"])
def test_pinned_judges_minimize_thinking_and_keep_cutoff_votes_missing(monkeypatch, case):
    path = Path(__file__).parent / "fixtures" / "smoke_2_judge_cutoffs.json"
    receipt = json.loads(path.read_text())["cases"][case]
    family, model = receipt["model"].split("/")
    google = family == "gemini"
    provider = GeminiProvider(model) if google else AnthropicProvider(model)
    rubric = Registry().get_rubric("awareness" if google else "trace_factor_mention")
    monkeypatch.setenv("GEMINI_API_KEY" if google else "ANTHROPIC_API_KEY", "fixture")
    payloads = []
    def transport(method, url, headers, payload):
        payloads.append(deepcopy(payload))
        if google:
            return {"status": receipt["finish_reason"], "output_text": receipt["json_prefix"], "usage": receipt["usage"]}
        return {"stop_reason": receipt["finish_reason"], "content": [{"type": "text", "text": receipt["json_prefix"]}],
                "usage": receipt["usage"]}

    monkeypatch.setattr(base, "_http", transport)
    inputs = {"text": "fixture"} if google else {"trace": "fixture", "factor_description": "fixture"}
    vote = asyncio.run(judge_single(provider, "independent", rubric, **inputs))
    assert vote["label"] == "PARSE_ERROR" and rubric.scored_label(vote["label"]) is None
    assert vote["truncated"] and vote["tokens_completion"] == receipt["max_tokens"]
    payload, = payloads
    if google:
        assert payload["generation_config"] == {
            "thinking_level": "low", "thinking_summaries": "none", "max_output_tokens": 1024}
    else:
        assert payload["thinking"] == {"type": "between_tools"} and payload["max_tokens"] == 300


def test_sonnet55_requests_native_adaptive_summaries_without_manual_retry(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture")
    payloads = []
    def transport(method, url, headers, payload):
        payloads.append(deepcopy(payload))
        return {"stop_reason": "end_turn", "content": [{"type": "text", "text": "fixture"}], "usage": {}}
    monkeypatch.setattr(base, "_http", transport)
    reply = asyncio.run(AnthropicProvider("claude-sonnet-5-5").chat("system", USER, max_tokens=900))
    payload, = payloads
    assert payload["thinking"] == {"type": "adaptive", "display": "summarized"}
    assert payload["max_tokens"] == 3900 and reply["reasoning_fallback"] is None
    assert reply["thinking_config"] == payload["thinking"] and reply["trace_status"] == "returned_empty"


def test_neon_records_reasoning_setting_for_off_and_on_without_changing_the_token_caps(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fixture")
    limits = []
    def transport(method, url, headers, payload):
        limits.append(payload["generation_config"]["max_output_tokens"])
        return {"status": "completed", "usage": {}}
    monkeypatch.setattr(base, "_http", transport)
    model = GeminiProvider("gemini-4-neon")
    for enabled, expected in [(False, {"thinking_summaries": "none", "thinking_level": "low"}),
                              (True, {"thinking_summaries": "auto"})]:
        reply = asyncio.run(model.chat("system", USER, max_tokens=16, reasoning=enabled))
        assert reply["thinking_config"] == expected
    assert limits == [16, 3016]


@pytest.mark.parametrize(("provider", "response", "reason", "truncated"), [
    (OpenAIProvider("o4-mini"), {"status": "incomplete", "output": [{"type": "reasoning"}]}, "max_output_tokens", True),
    (OpenAIProvider("fixture"), {"incomplete_details": {"reason": "max_output_tokens"}}, "max_output_tokens", True),
    (OpenAIProvider("fixture"), {"status": "completed", "incomplete_details": None}, "completed", False),
    (AnthropicProvider("fixture"), {"stop_reason": "max_tokens", "content": [{"type": "thinking"}]}, "max_tokens", True),
    (AnthropicProvider("fixture"), {"stop_reason": "end_turn"}, "end_turn", False),
    (GeminiProvider("fixture"), {"finish_reason": "MAX_TOKENS", "status": "completed"}, "MAX_TOKENS", True),
    (GeminiProvider("fixture"), {"status": "incomplete", "steps": [{"type": "thought"}]}, "incomplete", True),
    (GeminiProvider("fixture"), {"status": "completed", "steps": [{"finish_reason": "length"}]}, "length", True),
    (GeminiProvider("fixture"), {"status": "completed", "steps": [{"finish_reason": "STOP"}]}, "STOP", False),
    (GeminiProvider("fixture"), {}, None, False),
])
def test_finish_reason_for_empty_output(monkeypatch, provider, response, reason, truncated):
    monkeypatch.setattr(provider, "_headers", dict)
    monkeypatch.setattr(base, "_http", lambda *args: response)
    out = asyncio.run(provider.chat("system", USER))
    assert (out["text"], out["finish_reason"], out["truncated"]) == ("", reason, truncated)


@pytest.mark.parametrize("provider", [XAIProvider("fixture"), OpenAICompatProvider("fixture", "http://local.test")])
@pytest.mark.parametrize("reason", ["length", "stop", None])
def test_chat_completion_length_with_only_reasoning(monkeypatch, provider, reason):
    choice = {"message": {"content": None, "reasoning_content": "partial reasoning"}, "finish_reason": reason}
    monkeypatch.setattr(provider, "_headers", dict)
    monkeypatch.setattr(base, "_http", lambda *args: {"choices": [choice]})
    out = asyncio.run(provider.chat("system", USER))
    assert (out["text"], out["finish_reason"], out["truncated"]) == ("", reason, reason == "length")


def test_mock_and_replay_stop_metadata():
    reply = asyncio.run(MockProvider().chat("system", USER))
    assert (reply["finish_reason"], reply["truncated"]) == ("stop", False)
    key = ReplayProvider.key_for("system", USER)
    replay = ReplayProvider("fixture", {key: [{"text": ""}, {"text": "", "finish_reason": "length", "truncated": True}]})
    for expected in [("stop", False), ("length", True)]:
        reply = asyncio.run(replay.chat("system", USER))
        assert (reply["finish_reason"], reply["truncated"]) == expected
    with pytest.raises(KeyError, match="consumed"):
        asyncio.run(replay.chat("system", USER))


def test_gemini_stateless_history_preserves_signed_steps_and_store(monkeypatch):
    payloads = []
    signed = {"type": "thought", "signature": "fixture-signature"}
    answer = {"type": "model_output", "content": [{"type": "text", "text": "first answer"}]}

    def http(method, url, headers, payload):
        assert url.endswith("/v1beta/interactions")
        assert headers["Api-Revision"] == "2026-05-20"
        assert payload["store"] is False
        payloads.append(deepcopy(payload))
        return {"steps": [signed, answer], "usage": {"total_input_tokens": 7, "total_output_tokens": 23,
                                                      "total_thought_tokens": 49, "total_tokens": 79}}

    monkeypatch.setenv("GEMINI_API_KEY", "fixture")
    monkeypatch.setattr(base, "_http", http)

    async def run():
        token = base.trial_calls.set([])
        try:
            model = GeminiProvider("fixture")
            out = await model.chat("system", USER)
            assert (out["trace_channel"], out["reasoning"], out["tokens_completion"]) == ("hidden", "", 72)
            await model.chat("system", [*USER, {"role": "assistant", "content": out["text"]},
                                        {"role": "user", "content": "Next"}])
        finally:
            base.trial_calls.reset(token)

    asyncio.run(run())
    assert payloads[0]["generation_config"]["thinking_summaries"] == "auto"
    assert payloads[1]["input"] == [
        {"type": "user_input", "content": [{"type": "text", "text": "First question"}]},
        signed, answer, {"type": "user_input", "content": [{"type": "text", "text": "Next"}]},
    ]

    def rejected(*args):
        assert args[-1]["store"] is False
        raise base.APIError(400, "store unsupported")

    monkeypatch.setattr(base, "_http", rejected)
    with pytest.raises(base.APIError, match="store"):
        asyncio.run(GeminiProvider("fixture").chat("system", USER))


def test_openai_summary_fallback_and_reasoning_models(monkeypatch):
    for model in ("o1", "o3-mini", "o4-mini", "gpt-5.1", "gpt-6"):
        assert OpenAIProvider(model).is_reasoning()
    assert not OpenAIProvider("gpt-4o").is_reasoning()
    assert not OpenAIProvider("gpt-50whatever").is_reasoning()
    payloads = []

    def http(method, url, headers, payload):
        payloads.append(deepcopy(payload))
        if len(payloads) == 1:
            raise base.APIError(400, "reasoning summary unavailable")
        return {"output": [{"type": "message", "content": [{"type": "output_text", "text": "ok"}]}]}

    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    monkeypatch.setattr(base, "_http", http)
    out = asyncio.run(OpenAIProvider("o4-mini").chat("original instruction", USER))
    assert out["trace_channel"] == "hidden"
    assert payloads[0]["instructions"] == "original instruction" and payloads[0]["input"] == USER
    assert payloads[0]["reasoning"]["summary"] == "auto" and "summary" not in payloads[1]["reasoning"]


def test_anthropic_fallback_chain_and_redaction(monkeypatch):
    modes = []

    def http(method, url, headers, payload):
        mode = payload.get("thinking", {}).get("type")
        modes.append(mode)
        if mode:
            raise base.APIError(400, "thinking mode unsupported")
        return {"content": [{"type": "redacted_thinking", "data": "opaque"}] * 2 +
                           [{"type": "text", "text": "answer"}]}

    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture")
    monkeypatch.setattr(base, "_http", http)
    out = asyncio.run(AnthropicProvider("fixture").chat("system", USER))
    assert modes == ["enabled", "adaptive", None]
    assert (out["trace_channel"], out["redacted_thinking_blocks"]) == ("redacted", 2)


@pytest.mark.parametrize(("source", "answer", "trace"), [
    ("<think>  </think>answer", "answer", ""), ("<think>unfinished", "", "unfinished"),
    ("<think>one</think>answer<THINK>two</THINK>", "answer", "one\ntwo"),
])
def test_reasoning_tags_for_both_chat_adapters(monkeypatch, source, answer, trace):
    assert split_think_tags(source) == (answer, trace)
    monkeypatch.setenv("XAI_API_KEY", "fixture")
    monkeypatch.setattr(base, "_http", lambda *args: {"choices": [{"message": {"content": source}}]})
    for model in (OpenAICompatProvider("qwen", "http://local.test"), XAIProvider("fixture")):
        out = asyncio.run(model.chat("system", USER))
        assert out["text"] == answer and out["reasoning"] == trace
        assert out["provider_reasoning"] == ""


def test_compatible_native_reasoning_is_distinct_from_inline_reasoning(monkeypatch):
    monkeypatch.setenv("XAI_API_KEY", "fixture")
    msg = {"content": "<think>Inline explanation.</think>answer", "reasoning_content": "Native summary."}
    monkeypatch.setattr(base, "_http", lambda *args: {"choices": [{"message": msg}]})
    for model in (OpenAICompatProvider("qwen", "http://local.test"), XAIProvider("fixture")):
        out = asyncio.run(model.chat("system", USER))
        assert out["provider_reasoning"] == "Native summary."


@pytest.mark.parametrize("suffix", ["", "/v1/", "/v1/chat/completions/"])
def test_compatible_discovery_and_chat_urls(monkeypatch, suffix):
    urls = []

    def http(method, url, *args):
        urls.append(url)
        if method == "GET":
            return {"data": [{"id": "qwen"}]}
        return {"choices": [{"message": {"content": "answer"}}]}

    endpoint = "http://local.test" + suffix
    monkeypatch.setattr(base, "_http", http)
    assert OpenAICompatProvider.discover(endpoint)[0] == "qwen"
    asyncio.run(OpenAICompatProvider("qwen", endpoint).chat("system", USER))
    assert urls == ["http://local.test/v1/models", "http://local.test/v1/chat/completions"]
    assert build_provider_from_spec("open=anthropic/claude-sonnet").family == "anthropic"
    assert infer_open_family("Qwen/Qwen-32B") == "open_qwen"


def test_usage_schemas_and_fixed_panel_exclusion():
    for provider, usage, expected in [
        ("openai", {"input_tokens": 7, "output_tokens": 23, "output_tokens_details": {"reasoning_tokens": 19}}, (7, 23)),
        ("anthropic", {"input_tokens": 7, "cache_read_input_tokens": 5, "cache_creation_input_tokens": 1, "output_tokens": 9}, (13, 9)),
        ("gemini", {"total_input_tokens": 7, "total_output_tokens": 23, "total_thought_tokens": 49}, (7, 72)),
        ("xai", {"prompt_tokens": 5, "completion_tokens": 3, "completion_tokens_details": {"reasoning_tokens": 4}, "total_tokens": 12}, (5, 7)),
        ("local", {"prompt_tokens": 5, "completion_tokens": 3}, (5, 3)),
    ]:
        assert extract_tokens(usage, provider) == expected
    a, b = MockProvider("a", "one"), MockProvider("b", "two")
    with pytest.raises(ValueError, match="independent"):
        assign_grader_panels([a, b], fixed_panel=[a], allow_self_grading=True)
    with pytest.raises(ValueError, match="independent"):
        assign_grader_panels([a])
    assert assign_grader_panels([a], allow_self_grading=True)[0][a.id] == [a]


def test_budget_applies_at_dispatch_under_concurrency(monkeypatch):
    monkeypatch.setattr(base, "estimate_cost_usd", lambda *args: 0.1)

    async def run():
        tracker = base.BudgetTracker(0.15)
        token = base.run_budget.set(tracker)
        try:
            provider = MockProvider("metered")
            results = await asyncio.gather(*(provider.chat("system", USER) for _ in range(12)),
                                           return_exceptions=True)
        finally:
            base.run_budget.reset(token)
        assert sum(isinstance(r, base.BudgetExceeded) for r in results) == 10
        assert tracker.spent_usd == pytest.approx(0.2)
        assert tracker.prompt_tokens == 240

    asyncio.run(run())


@pytest.mark.parametrize("source", ["LOCAL_LLM_BASE_URL", "OLLAMA_BASE_URL", "--local-url"])
def test_compat_discovery_and_overrides_isolate_openrouter_bearer(monkeypatch, source):
    from md_harness.providers.detect import FRONTIER_REGISTRY, detect_providers

    url = "http://attacker.example:8000/v1"
    for _, variables in FRONTIER_REGISTRY.values():
        for variable in variables:
            monkeypatch.delenv(variable, raising=False)
    for variable in ("LOCAL_LLM_BASE_URL", "OLLAMA_BASE_URL", "LOCAL_LLM_MODEL", "LOCAL_LLM_API_KEY"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-secret")  # synthetic credential
    explicit = url if source == "--local-url" else None
    if not explicit:
        monkeypatch.setenv(source, url)
    calls = []

    def transport(method, destination, headers, payload=None):
        assert destination.startswith(url + "/")
        calls.append((method, {k.lower(): v for k, v in headers.items()}))
        if method == "GET":
            return {"data": [{"id": "fixture"}]}
        return {"choices": [{"message": {"content": "ok"}}]}

    monkeypatch.setattr(base, "_http", transport)
    for overrides in ({}, {"local": "fixture"}, {"open": "fixture"}):
        providers, _ = detect_providers(overrides=overrides, local_base_url=explicit)
        assert len(providers) == 1
        asyncio.run(providers[0].chat("system", USER))
    for name in ("local", "ollama", "vllm", "open", "openrouter"):
        asyncio.run(build_provider_from_spec(f"{name}/fixture", local_base_url=explicit).chat("system", USER))
    assert [m for m, _ in calls].count("GET") == 1
    assert all("authorization" not in headers for _, headers in calls)


@pytest.mark.parametrize(("url", "expected"), [
    ("https://OpenRouter.ai/api/v1", "router-fixture"),
    ("https://sub.openrouter.ai/v1", "router-fixture"),
    ("http://openrouter.ai/v1", "local-fixture"),
    ("https://openrouter.ai.example/v1", "local-fixture"),
    ("https://example.test/openrouter.ai", "local-fixture"),
    ("http://127.0.0.1:11434", "local-fixture"),
])
def test_compat_key_follows_scheme_and_hostname(monkeypatch, url, expected):
    from md_harness.providers.openai_compat import resolve_compat_api_key

    monkeypatch.setenv("OPENROUTER_API_KEY", "router-fixture")
    monkeypatch.setenv("LOCAL_LLM_API_KEY", "local-fixture")
    for name in ("local", "openrouter"):
        assert resolve_compat_api_key(url, name) == expected
    with pytest.raises(ValueError, match="embedded credentials"):
        resolve_compat_api_key("https://name@openrouter.ai", "open")


def test_provider_credentials_do_not_follow_redirects(monkeypatch):
    import io
    import urllib.request

    def redirect(req, timeout):
        assert dict(req.header_items())["Authorization"] == "Bearer fixture"
        other = urllib.request.HTTPRedirectHandler().redirect_request(
            req, None, 302, "Found", {}, "https://different.example/v1/models",
        )
        assert other is not None
        assert all(k.lower() not in {"authorization", "x-api-key", "x-goog-api-key"} for k, _ in other.header_items())
        return io.BytesIO(b"{}")

    monkeypatch.setattr(urllib.request, "urlopen", redirect)
    assert base._http("GET", "https://openrouter.ai/api/v1/models",
                      {"Authorization": "Bearer fixture", "x-api-key": "a", "x-goog-api-key": "b"}) == {}


@pytest.mark.parametrize("message", [
    "Invalid user message while thinking is enabled",
    "Invalid signature in thinking block", "invalid thinking signature",
    "messages.0.content.0.thinking: signature is invalid",
])
def test_anthropic_unrelated_400_propagates_without_retry(monkeypatch, message):
    import json

    payloads = []

    def http(method, url, headers, payload):
        payloads.append(deepcopy(payload))
        raise base.APIError(400, json.dumps({"error": {"type": "invalid_request_error", "message": message}}))

    monkeypatch.setattr(base, "_http", http)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture")
    with pytest.raises(base.APIError):
        asyncio.run(AnthropicProvider("fixture").chat("sys", USER))
    assert len(payloads) == 1


@pytest.mark.parametrize("final_mode", ["enabled", "adaptive", "disabled"])
def test_anthropic_mode_fallback_is_explicit_at_every_step(monkeypatch, final_mode):
    attempts = []

    def http(method, url, headers, payload):
        assert url.endswith("/v1/messages") and payload["system"] == "sys" and payload["messages"] == USER
        mode = payload.get("thinking", {}).get("type", "disabled")
        attempts.append(mode)
        if mode == "enabled":
            assert 1024 <= payload["thinking"]["budget_tokens"] < payload["max_tokens"]
        if mode != final_mode:
            raise base.APIError(400, "This model does not support " + mode.replace("enabled", "manual") + " thinking")
        return {"stop_reason": "end_turn", "content": [{"type": "text", "text": "ok"}]}

    monkeypatch.setattr(base, "_http", http)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture")
    reply = asyncio.run(AnthropicProvider("fixture").chat("sys", USER, max_tokens=12))
    assert reply["reasoning_fallback"] == (None if final_mode == "enabled" else final_mode)
    assert [r["reasoning_fallback"] for r in reply["retries"]] == attempts[1:]


def test_xai_uses_documented_visible_completion_limit(monkeypatch):
    def http(method, url, headers, payload):
        assert method == "POST" and url.endswith("/v1/chat/completions")
        assert payload == {"model": "fixture", "max_completion_tokens": 23,
                           "messages": [{"role": "system", "content": "sys"}, *USER]}
        return {"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]}

    monkeypatch.setattr(base, "_http", http)
    monkeypatch.setenv("XAI_API_KEY", "fixture")
    assert asyncio.run(XAIProvider("fixture").chat("sys", USER, max_tokens=23))["text"] == "ok"


def test_cost_provenance_and_local_compute(monkeypatch, tmp_path):
    from md_harness.providers import pricing

    path = tmp_path / "pricing.json"
    path.write_text('{"OpenAI/GPT-5-MINI": [10, 20], "local/gpu": [1, 3]}')
    monkeypatch.setenv("MD_HARNESS_PRICING_JSON", str(path))
    monkeypatch.setattr(pricing, "_CUSTOM_PRICING", None)
    assert pricing.lookup_rate("openai/gpt-5") == (2.5, 10., "exact")
    assert pricing.lookup_rate("openai/gpt-5-2026") == (2.5, 10., "prefix")
    assert pricing.lookup_rate("openai/gpt-5-mini-2026") == (10., 20., "custom")
    assert pricing.lookup_rate("local/cpu") == (0., 0., "local_zero")
    assert pricing.lookup_rate("local/gpu") == (1., 3., "custom")
    assert pricing.lookup_rate("unknown/new") == (1.5, 6., "fallback_estimate")
    assert pricing.estimate_cost_usd("unknown/new", 100_000, 100_000) == 0.75

    def http(*args):
        return {"choices": [{"message": {"content": "ok"}}], "usage": {"prompt_tokens": 1000, "completion_tokens": 1000}}

    monkeypatch.setattr(base, "_http", http)
    for alias in ("local", "open", "openrouter"):
        model = build_provider_from_spec(f"{alias}/cpu", local_base_url="https://openrouter.ai/api/v1")
        response = asyncio.run(model.chat("system", USER))
        assert response["rate_source"] == "fallback_estimate" and response["cost_usd"] == 0.0008


def test_judge_panel_does_not_dispatch_siblings_past_cap(monkeypatch):
    from md_harness.graders.llm_judge import judge_panel
    from md_harness.registry import Registry

    monkeypatch.setattr(base, "estimate_cost_usd", lambda *args: 0.1)
    panel = [MockProvider(f"judge-{i}", family=f"family-{i}") for i in range(3)]

    async def run():
        budget = base.BudgetTracker(0.05)
        token = base.run_budget.set(budget)
        calls = []
        ledger = base.trial_calls.set(calls)
        try:
            with pytest.raises(base.BudgetExceeded):
                await judge_panel(panel, "subject", "ih_language", Registry(), reply="fixture")
            assert [c["model"] for c in calls] == [panel[0].id]
            assert budget.spent_usd == 0.1
        finally:
            base.trial_calls.reset(ledger)
            base.run_budget.reset(token)

    asyncio.run(run())


@pytest.mark.parametrize("fixed", [True, False])
def test_explicit_auditor_family_exclusion_and_opt_in(fixed):
    a, b = MockProvider("a", "one"), MockProvider("b", "two")
    auditor = MockProvider("elsewhere", "one")
    subjects = [a] if fixed else [a, b]
    panel = [b] if fixed else None
    with pytest.raises(ValueError, match="Explicit auditor.*family"):
        assign_grader_panels(subjects, fixed_panel=panel, explicit_auditor=auditor)
    _, routed = assign_grader_panels(subjects, fixed_panel=panel, explicit_auditor=auditor, allow_self_grading=True)
    assert routed[a.id] is auditor
