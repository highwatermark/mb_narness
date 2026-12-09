"""Offline request, billing, provenance and fallback contracts for the five adapters."""
from __future__ import annotations

import asyncio
from copy import deepcopy

import pytest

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

USER = [{"role": "user", "content": "First question"}]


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
