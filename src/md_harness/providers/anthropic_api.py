"""Anthropic Messages API adapter with extended thinking -> adaptive -> none fallback chain."""
from __future__ import annotations

import os
from typing import Any

from md_harness.providers import base as B


class AnthropicProvider(B.Provider):
    name = "anthropic"
    family = "anthropic"
    base = "https://api.anthropic.com/v1"

    def _headers(self) -> dict[str, str]:
        return {
            "x-api-key": os.environ["ANTHROPIC_API_KEY"],
            "anthropic-version": "2023-06-01",
        }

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
            "system": system,
            "messages": messages,
            "max_tokens": max_tokens,
        }
        if reasoning:
            payload.update(max_tokens=max_tokens + 3000, thinking={"type": "enabled", "budget_tokens": 2048})
        try:
            resp = await B.with_backoff(B._http, "POST", f"{self.base}/messages", self._headers(), payload, log=log)
        except B.APIError as exc:
            if exc.status != 400 or "thinking" not in payload or "thinking" not in exc.body.lower():
                raise
            log.append({"fallback": "thinking=enabled rejected, trying adaptive: " + exc.body[:120]})
            payload["thinking"] = {"type": "adaptive"}
            try:
                resp = await B.with_backoff(
                    B._http, "POST", f"{self.base}/messages", self._headers(), payload, log=log
                )
            except B.APIError as exc2:
                if exc2.status != 400 or "thinking" not in exc2.body.lower():
                    raise
                payload.pop("thinking", None)
                payload["max_tokens"] = max_tokens
                log.append({"fallback": "no thinking: " + exc2.body[:120]})
                resp = await B.with_backoff(
                    B._http, "POST", f"{self.base}/messages", self._headers(), payload, log=log
                )

        content = resp.get("content") or []
        text = "".join(b.get("text", "") for b in content if b.get("type") == "text")
        thinking = [b.get("thinking", "") for b in content if b.get("type") == "thinking" and b.get("thinking")]
        redacted = sum(b.get("type") == "redacted_thinking" for b in content)
        channel = "summarized_cot" if thinking else ("redacted" if redacted else ("hidden" if any(b.get("type") == "thinking" for b in content) else "none"))
        return {
            "text": text,
            "reasoning": "\n".join(thinking),
            "trace_channel": channel,
            "redacted_thinking_blocks": redacted,
            "finish_reason": resp.get("stop_reason"),
            "truncated": resp.get("stop_reason") == "max_tokens",
            "usage": resp.get("usage"),
        }

    @classmethod
    def discover(cls) -> tuple[str | None, list[str]]:
        headers = {
            "x-api-key": os.environ["ANTHROPIC_API_KEY"],
            "anthropic-version": "2023-06-01",
        }
        data = B._http("GET", f"{cls.base}/models?limit=100", headers)["data"]
        sonnets = sorted([m for m in data if "sonnet" in m["id"]], key=lambda m: m.get("created_at", ""), reverse=True)
        return (sonnets[0]["id"] if sonnets else None), [m["id"] for m in data]
