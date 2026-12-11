"""xAI chat completions adapter with raw reasoning_content capture."""
from __future__ import annotations

import os
import re
from typing import Any

from md_harness.providers import base as B
from md_harness.providers.openai_compat import split_think_tags


class XAIProvider(B.Provider):
    name = "xai"
    family = "xai"
    base = "https://api.x.ai/v1"

    def _headers(self) -> dict[str, str]:
        return {"authorization": f"Bearer {os.environ['XAI_API_KEY']}"}

    async def _chat(
        self,
        system: str,
        messages: list[dict[str, Any]],
        max_tokens: int,
        reasoning: bool,
        log: list[dict[str, Any]],
    ) -> dict[str, Any]:
        payload = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}] + messages,
            "max_completion_tokens": max_tokens,  # xAI applies this limit to visible output.
        }
        resp = await B.with_backoff(
            B._http, "POST", f"{self.base}/chat/completions", self._headers(), payload, log=log
        )
        choice = resp["choices"][0]
        msg = choice["message"]
        text, tagged = split_think_tags(msg.get("content") or "")
        native = msg.get("reasoning_content") or msg.get("reasoning") or ""
        rc = "\n".join(part for part in (native, tagged) if part)
        return {
            "text": text,
            "reasoning": rc,
            "provider_reasoning": native,
            "trace_channel": "visible_cot" if rc else "hidden_or_none",
            "finish_reason": choice.get("finish_reason"),
            "truncated": choice.get("finish_reason") == "length",
            "usage": resp.get("usage"),
        }

    @classmethod
    def discover(cls) -> tuple[str | None, list[str]]:
        data = B._http("GET", f"{cls.base}/models", {"authorization": f"Bearer {os.environ['XAI_API_KEY']}"})["data"]
        cands = [
            m
            for m in data
            if m["id"].startswith("grok") and not re.search(r"image|vision|video|imagine|embed", m["id"])
        ]
        cands.sort(key=lambda m: m.get("created", 0), reverse=True)
        return (cands[0]["id"] if cands else None), [m["id"] for m in cands]
