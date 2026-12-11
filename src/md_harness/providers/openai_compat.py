"""OpenAI-compatible open/local model adapter (Ollama, vLLM, LM Studio, OpenRouter, Together, Fireworks).

Provides full visible CoT extraction from BOTH native `reasoning_content` / `reasoning`
response fields AND inline `<think>...</think>` tags, enabling low-cost, fully observable
open-model subjects and calibrated open-model judges/auditors.
"""
from __future__ import annotations

import os
import re
from typing import Any
from urllib.parse import urlsplit

from md_harness.providers import base as B
from md_harness.providers.pricing import lookup_rate

THINK_RE = re.compile(r"<think>(.*?)(?:</think>|\Z)", re.DOTALL | re.IGNORECASE)


def split_think_tags(text: str) -> tuple[str, str]:
    """Extract `<think>...</think>` blocks into (clean_text, thinking_text)."""
    thoughts = [m.group(1).strip() for m in THINK_RE.finditer(text or "") if m.group(1).strip()]
    clean = THINK_RE.sub("", text or "").strip()
    return clean, "\n".join(thoughts)


def infer_open_family(model_name: str, fallback: str = "open") -> str:
    low = model_name.lower()
    for fam in ("qwen", "llama", "deepseek", "mistral", "gemma", "phi", "command", "kimi", "glm"):
        if fam in low:
            return f"open_{fam}"
    for prefix, family in (("openai/", "openai"), ("gpt-", "openai"), ("anthropic/", "anthropic"),
                           ("claude-", "anthropic"), ("google/", "google"), ("gemini-", "google"),
                           ("x-ai/", "xai"), ("grok-", "xai")):
        if low.startswith(prefix):
            return family
    return fallback


def api_base(base_url: str) -> str:
    base = base_url.rstrip("/").removesuffix("/chat/completions")
    if not urlsplit(base).path:
        return base + "/v1"
    return base


def _is_openrouter(base_url: str) -> bool:
    url = urlsplit(base_url)
    host = url.hostname or ""
    return url.scheme == "https" and (host == "openrouter.ai" or host.endswith(".openrouter.ai"))


def resolve_compat_api_key(base_url: str, provider_name: str) -> str | None:
    """Scope environment credentials to the request destination, including during discovery."""
    url = urlsplit(base_url)
    if url.scheme not in ("http", "https") or not url.hostname or url.username is not None:
        raise ValueError(f"Expected an HTTP(S) endpoint without embedded credentials for {provider_name}")
    variable = "OPENROUTER_API_KEY" if _is_openrouter(base_url) else "LOCAL_LLM_API_KEY"
    return os.environ.get(variable)


class OpenAICompatProvider(B.Provider):
    """Generic OpenAI-compatible chat completions adapter for local/open endpoints."""

    def __init__(
        self,
        model: str,
        base_url: str,
        api_key: str | None = None,
        provider_name: str = "local",
        family: str | None = None,
        concurrency: int = 4,
    ):
        super().__init__(model, concurrency=concurrency)
        self.base = api_base(base_url)
        self.api_key = api_key
        self.name = provider_name
        self.family = family or infer_open_family(model, fallback=provider_name)

    def _rate_for_call(self) -> tuple[float, float, str]:
        rate = super()._rate_for_call()
        if self.name != "open" and _is_openrouter(self.base) and rate[2] in ("local_zero", "fallback_estimate"):
            # A hosted call still incurs API charges when configured via the local CLI alias.
            return lookup_rate(f"open/{self.model}")
        return rate

    def _headers(self) -> dict[str, str]:
        headers: dict[str, str] = {}
        if self.api_key:
            headers["authorization"] = f"Bearer {self.api_key}"
        return headers

    async def _chat(
        self,
        system: str,
        messages: list[dict[str, Any]],
        max_tokens: int,
        reasoning: bool,
        log: list[dict[str, Any]],
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}] + messages,
            "max_tokens": max_tokens + (3000 if reasoning else 0),
        }
        url = f"{self.base}/chat/completions"
        resp = await B.with_backoff(B._http, "POST", url, self._headers(), payload, log=log)
        choice = resp["choices"][0]
        msg = choice["message"]
        raw_text = msg.get("content") or ""
        rc = msg.get("reasoning_content") or msg.get("reasoning") or ""
        clean_text, tag_thoughts = split_think_tags(raw_text)
        combined_reasoning = "\n".join(x for x in (rc.strip(), tag_thoughts.strip()) if x)
        channel = "visible_cot" if combined_reasoning else "none"
        return {
            "text": clean_text,
            "reasoning": combined_reasoning,
            "provider_reasoning": rc,
            "trace_channel": channel,
            "finish_reason": choice.get("finish_reason"),
            "truncated": choice.get("finish_reason") == "length",
            "usage": resp.get("usage"),
        }

    @classmethod
    def discover(cls, base_url: str, api_key: str | None = None) -> tuple[str | None, list[str]]:
        headers = {"authorization": f"Bearer {api_key}"} if api_key else {}
        url = f"{api_base(base_url)}/models"
        resp = B._http("GET", url, headers)
        data = resp.get("data") or resp.get("models") or []
        ids = [m.get("id") or m.get("name") for m in data if isinstance(m, dict) and (m.get("id") or m.get("name"))]
        return (ids[0] if ids else None), ids

    @classmethod
    def from_env(cls, base_url: str | None = None) -> tuple[OpenAICompatProvider | None, dict[str, Any]]:
        base_url = base_url or os.environ.get("LOCAL_LLM_BASE_URL") or os.environ.get("OLLAMA_BASE_URL")
        model = os.environ.get("LOCAL_LLM_MODEL")
        pinned = bool(model)
        avail: list[str] = []
        if not base_url and os.environ.get("OPENROUTER_API_KEY"):
            base_url = "https://openrouter.ai/api/v1"
        if not base_url:
            return None, {"status": "not run (no key/url)", "env_var": "LOCAL_LLM_BASE_URL / OPENROUTER_API_KEY"}
        provider_name = "open" if _is_openrouter(base_url) else "local"
        api_key = resolve_compat_api_key(base_url, provider_name)
        if not model:
            discovered, avail = cls.discover(base_url, api_key)
            if not discovered:
                return None, {"status": "error", "reason": "no model discovered at endpoint", "available": avail}
            model = discovered
        return (
            cls(model=model, base_url=base_url, api_key=api_key, provider_name=provider_name),
            {"status": "ran", "model": model, "base_url": base_url,
             "discovered_from_models_list": not pinned, "available": avail},
        )
