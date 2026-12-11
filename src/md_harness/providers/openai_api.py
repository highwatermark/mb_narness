"""OpenAI Responses API adapter with automatic reasoning summary capture and fallback."""
from __future__ import annotations

import os
import re
from typing import Any

from md_harness.providers import base as B


class OpenAIProvider(B.Provider):
    name = "openai"
    family = "openai"
    base = "https://api.openai.com/v1"

    def _headers(self) -> dict[str, str]:
        return {"authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"}

    def is_reasoning(self) -> bool:
        return bool(re.match(r"^(?:o\d+|gpt-[56])(?:[.-]|$)", self.model))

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
            "instructions": system,
            "input": messages,
            "store": False,
        }
        if self.is_reasoning():
            payload["max_output_tokens"] = max_tokens + (4000 if reasoning else 0)
            payload["reasoning"] = {"effort": "medium" if reasoning else ("none" if self.model.startswith("gpt-5.5") else "low")}
            if reasoning:
                payload["reasoning"]["summary"] = "auto"
        else:
            payload["max_output_tokens"] = max_tokens

        try:
            resp = await B.with_backoff(B._http, "POST", f"{self.base}/responses", self._headers(), payload, log=log)
        except B.APIError as exc:
            if (exc.status == 400 and not B.request_rejection_kind(exc.status, exc.body)
                    and "summary" in exc.body.lower() and "summary" in payload.get("reasoning", {})):
                payload["reasoning"].pop("summary", None)
                log.append({"fallback": "reasoning summary unavailable"})
                resp = await B.with_backoff(
                    B._http, "POST", f"{self.base}/responses", self._headers(), payload, log=log
                )
            else:
                raise

        text_parts: list[str] = []
        summary_parts: list[str] = []
        summary_block_types: list[str] = []
        reasoning_items = 0
        for item in resp.get("output", []):
            if item.get("type") == "message":
                text_parts += [c.get("text", "") for c in item.get("content", []) if c.get("type") == "output_text"]
            elif item.get("type") == "reasoning":
                reasoning_items += 1
                summary_block_types.extend(s.get("type", "unknown") for s in item.get("summary") or [])
                summary_parts += [s["text"] for s in (item.get("summary") or []) if s.get("text")]
        channel = ("summarized_cot" if summary_parts else "hidden") if self.is_reasoning() else "none"
        status = resp.get("status") or "completed"
        truncated = status == "incomplete" or (resp.get("incomplete_details") or {}).get("reason") == "max_output_tokens"
        requested = self.is_reasoning() and reasoning
        sent = "summary" in payload.get("reasoning", {})
        trace_status = "returned_with_content" if any(s.strip() for s in summary_parts) else (
            "returned_empty" if sent else ("requested" if requested else "not_requested"))
        return {
            "text": "".join(text_parts),
            "reasoning": "\n".join(summary_parts),
            "trace_channel": channel,
            "trace_requested": requested,
            "trace_status": trace_status,
            "summary_request_sent": sent,
            "reasoning_items": reasoning_items,
            "summary_block_types": summary_block_types,
            "finish_reason": "max_output_tokens" if truncated else status,
            "truncated": truncated,
            "usage": resp.get("usage"),
        }

    @classmethod
    def discover(cls) -> tuple[str | None, list[str]]:
        ids = [
            m["id"]
            for m in B._http("GET", f"{cls.base}/models", {"authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"})[
                "data"
            ]
        ]

        def rank(model_id: str) -> float:
            m = re.match(r"^gpt-(\d+(?:\.\d+)?)(o)?$", model_id)
            return (float(m.group(1)) + (0.05 if m.group(2) else 0.0)) if m else -1.0

        candidates = sorted((m for m in ids if rank(m) >= 4), key=rank, reverse=True)
        return (candidates[0] if candidates else None), candidates
