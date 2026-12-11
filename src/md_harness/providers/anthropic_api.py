"""Anthropic Messages API adapter with extended thinking -> adaptive -> none fallback chain."""
from __future__ import annotations

import json
import os
import re
from typing import Any

from md_harness.providers import base as B


def _thinking_mode_rejected(exc: B.APIError) -> bool:
    if exc.status != 400:
        return False
    message = exc.body
    try:
        body = json.loads(message)
    except ValueError:
        body = None
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        message = str(body["error"].get("message", ""))
    # Classify the parameter error itself. A bad signed content block or an
    # unrelated field mentioned alongside thinking must surface to the caller.
    field = (r"(?:\b(?:extended |adaptive |manual )?thinking\b"
             r"(?:[. _](?:type|mode|enabled|adaptive|parameter|budget_tokens))?|\bbudget_tokens\b)")
    rejected = r"(?:unsupported|not supported|not allowed|unknown|invalid|not permitted)"
    return bool(re.search(
        rf"{field}['\"\s:=]*(?:is\s+)?{rejected}\b|"
        rf"{rejected}\s+(?:(?:value for|field|parameter|mode)\s*[:=]?\s*)?['\"]?{field}\b"
        r"(?![. _](?:block|signature|content)\b)|"
        rf"(?:does not support|doesn't support)\s+(?:extended |adaptive |manual )?thinking\b|"
        r"\b(?:thinking\.type|thinking\.budget_tokens|budget_tokens)\b.{0,35}\b(?:must be|should be|not supported)\b",
        message, re.IGNORECASE,
    ))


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
        sonnet55 = self.model == "claude-sonnet-5-5"
        if reasoning:
            payload["max_tokens"] = max_tokens + 3000
            payload["thinking"] = ({"type": "adaptive", "display": "summarized"} if sonnet55
                                   else {"type": "enabled", "budget_tokens": 2048})
        elif sonnet55:
            # Omitting thinking on Sonnet 5.5 enables adaptive thinking even for short JSON votes.
            payload["thinking"] = {"type": "between_tools"}
        fallback = None
        try:
            resp = await B.with_backoff(B._http, "POST", f"{self.base}/messages", self._headers(), payload, log=log)
        except B.APIError as exc:
            if sonnet55 or not reasoning or not _thinking_mode_rejected(exc):
                raise
            fallback = "adaptive"
            log.append({"reasoning_fallback": fallback, "fallback": "Manual thinking rejected, trying adaptive"})
            payload["thinking"] = {"type": "adaptive"}
            try:
                resp = await B.with_backoff(
                    B._http, "POST", f"{self.base}/messages", self._headers(), payload, log=log
                )
            except B.APIError as exc2:
                if not _thinking_mode_rejected(exc2):
                    raise
                payload.pop("thinking", None)
                payload["max_tokens"] = max_tokens
                fallback = "disabled"
                log.append({"reasoning_fallback": fallback, "fallback": "Adaptive thinking rejected, retrying without thinking"})
                resp = await B.with_backoff(
                    B._http, "POST", f"{self.base}/messages", self._headers(), payload, log=log
                )

        content = resp.get("content") or []
        text = "".join(b.get("text", "") for b in content if b.get("type") == "text")
        thinking = [b.get("thinking", "") for b in content if b.get("type") == "thinking" and b.get("thinking")]
        redacted = sum(b.get("type") == "redacted_thinking" for b in content)
        reason = resp.get("stop_reason")
        details = resp.get("stop_details") if reason == "refusal" else None
        if isinstance(details, dict):
            details = {k: B.redact(details[k]) if isinstance(details.get(k), str) else None
                       for k in ("type", "category", "explanation")}
        channel = "summarized_cot" if thinking else ("redacted" if redacted else ("hidden" if any(b.get("type") == "thinking" for b in content) else "none"))
        return {
            "text": text,
            "reasoning": "\n".join(thinking),
            "trace_channel": channel,
            "reasoning_fallback": fallback,
            "thinking_config": payload.get("thinking"),
            "redacted_thinking_blocks": redacted,
            "finish_reason": reason,
            "stop_details": details if isinstance(details, dict) else None,
            "truncated": reason == "max_tokens",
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
        ids = [m["id"] for m in sonnets]
        ids.extend(m["id"] for m in data if m["id"].startswith("claude-") and m["id"] not in ids)
        return (ids[0] if ids else None), ids
