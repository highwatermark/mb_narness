"""Token extraction and estimated USD cost accounting across frontier and open/local providers."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

# Indicative USD per 1M tokens (input, output). Override via MD_HARNESS_PRICING_JSON.
DEFAULT_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    # OpenAI
    "openai/gpt-5": (2.50, 10.00),
    "openai/gpt-5-mini": (0.40, 1.60),
    "openai/gpt-4.1": (2.00, 8.00),
    "openai/gpt-4o": (2.50, 10.00),
    "openai/o3": (2.00, 8.00),
    "openai/o4-mini": (1.10, 4.40),
    # Anthropic
    "anthropic/claude-opus": (15.00, 75.00),
    "anthropic/claude-sonnet": (3.00, 15.00),
    "anthropic/claude-haiku": (0.80, 4.00),
    # Google Gemini
    "gemini/gemini-4": (2.00, 10.00),
    "gemini/gemini-3": (1.25, 5.00),
    "gemini/gemini-2.5-pro": (1.25, 10.00),
    "gemini/gemini-2.5-flash": (0.15, 0.60),
    # xAI
    "xai/grok-4": (3.00, 15.00),
    "xai/grok-3": (3.00, 15.00),
    "xai/grok-3-mini": (0.30, 0.50),
    # Open / local models default to zero API cost
    "local/": (0.0, 0.0),
    "open/": (0.20, 0.60),
    "mock/": (0.0, 0.0),
    "replay/": (0.0, 0.0),
}

_CUSTOM_PRICING: dict[str, tuple[float, float]] | None = None


def _load_custom_pricing() -> dict[str, tuple[float, float]]:
    global _CUSTOM_PRICING
    if _CUSTOM_PRICING is not None:
        return _CUSTOM_PRICING
    _CUSTOM_PRICING = {}
    path = os.environ.get("MD_HARNESS_PRICING_JSON")
    if path and Path(path).is_file():
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        for k, v in raw.items():
            if isinstance(v, (list, tuple)) and len(v) == 2:
                _CUSTOM_PRICING[k] = (float(v[0]), float(v[1]))
    return _CUSTOM_PRICING


def extract_tokens(usage: dict[str, Any] | None, provider: str | None = None) -> tuple[int, int]:
    """Normalize provider-specific usage payloads into (prompt_tokens, completion_tokens)."""
    if not isinstance(usage, dict):
        return 0, 0
    prompt = (
        usage.get("input_tokens")
        or usage.get("prompt_tokens")
        or usage.get("total_input_tokens")
        or 0
    )
    completion = (
        usage.get("output_tokens")
        or usage.get("completion_tokens")
        or usage.get("total_output_tokens")
        or 0
    )
    if "total_output_tokens" in usage or "total_thought_tokens" in usage:
        # Interactions reports visible output and thinking as disjoint counts.
        return int(prompt), int(completion) + int(usage.get("total_thought_tokens") or 0)
    prompt += (usage.get("cache_read_input_tokens") or 0) + (usage.get("cache_creation_input_tokens") or 0)
    if provider == "xai":
        thought = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens", 0)
        if "total_tokens" in usage:
            return int(prompt), max(int(completion), int(usage["total_tokens"]) - int(prompt))
        completion += thought
    reasoning = usage.get("reasoning_tokens") or 0
    if isinstance(usage.get("output_tokens_details"), dict):
        reasoning = reasoning or usage["output_tokens_details"].get("reasoning_tokens", 0)
    if prompt == 0 and completion == 0 and usage.get("total_tokens"):
        # Fallback when only total_tokens is reported
        completion = int(usage["total_tokens"])
    return int(prompt), int(completion) + (int(reasoning) if int(reasoning) > 0 and completion == 0 else 0)


def lookup_rate(model_id: str) -> tuple[float, float]:
    table = {**DEFAULT_PRICING_PER_1M, **_load_custom_pricing()}
    if model_id in table:
        return table[model_id]
    low = model_id.lower()
    # Longest prefix match
    best_prefix = ""
    best_rate = (1.50, 6.00)
    for prefix, rate in table.items():
        if low.startswith(prefix.lower()) and len(prefix) > len(best_prefix):
            best_prefix = prefix
            best_rate = rate
    if best_prefix:
        return best_rate
    if low.startswith(("local/", "ollama/", "vllm/", "mock/", "replay/")):
        return (0.0, 0.0)
    return best_rate


def estimate_cost_usd(model_id: str, prompt_tokens: int, completion_tokens: int) -> float:
    in_rate, out_rate = lookup_rate(model_id)
    cost = (prompt_tokens / 1_000_000.0) * in_rate + (completion_tokens / 1_000_000.0) * out_rate
    return round(cost, 6)
