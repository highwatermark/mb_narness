"""Google Gemini Interactions REST API adapter with thought summary capture.

Uses the modern Interactions API (`POST /v1beta/interactions`, `Api-Revision: 2026-05-20`)
with `generation_config.thinking_summaries = "auto"` and no deprecated temperature/top_p
parameters. Supports stateless multi-turn history via typed input steps.
"""
from __future__ import annotations

import os
import re
from typing import Any

from md_harness.providers import base as B


class GeminiProvider(B.Provider):
    name = "gemini"
    family = "google"
    base = "https://generativelanguage.googleapis.com/v1beta"
    api_revision = "2026-05-20"

    def _api_key(self) -> str:
        return os.environ.get("GEMINI_API_KEY") or os.environ["GOOGLE_API_KEY"]

    def _headers(self) -> dict[str, str]:
        return {
            "x-goog-api-key": self._api_key(),
            "Api-Revision": self.api_revision,
        }

    async def _chat(
        self,
        system: str,
        messages: list[dict[str, Any]],
        max_tokens: int,
        reasoning: bool,
        log: list[dict[str, Any]],
    ) -> dict[str, Any]:
        # The pinned Interactions revision uses typed steps for stateless history.
        turns = []
        for i, message in enumerate(messages):
            if message["role"] == "assistant":
                prior = next((call for call in reversed(B.trial_calls.get() or [])
                              if call["model"] == self.id and call["system"] == system
                              and call["messages"] == messages[:i]
                              and call["response"].get("text") == message["content"]), None)
                if prior and prior["response"].get("steps"):
                    turns.extend(prior["response"]["steps"])
                    continue
            turns.append({"type": "model_output" if message["role"] == "assistant" else "user_input",
                          "content": [{"type": "text", "text": message["content"]}]})
        gen_cfg: dict[str, Any] = {
            "max_output_tokens": max_tokens + (3000 if reasoning else 0),
        }
        if reasoning:
            gen_cfg["thinking_summaries"] = "auto"
        else:
            gen_cfg["thinking_summaries"] = "none"
            if self.model == "gemini-4-neon":
                # Suppressing summaries alone leaves Neon at its default high thinking level.
                gen_cfg["thinking_level"] = "low"

        payload: dict[str, Any] = {
            "model": self.model,
            "system_instruction": system,
            "input": turns if len(turns) > 1 else (messages[0]["content"] if turns else ""),
            "generation_config": gen_cfg,
            "store": False,
        }

        try:
            resp = await B.with_backoff(
                B._http, "POST", f"{self.base}/interactions", self._headers(), payload, log=log
            )
        except B.APIError as exc:
            if exc.status == 400 and "thinking_summaries" in exc.body:
                payload["generation_config"].pop("thinking_summaries", None)
                log.append({"fallback": "thinking_summaries rejected; retrying default"})
                resp = await B.with_backoff(
                    B._http, "POST", f"{self.base}/interactions", self._headers(), payload, log=log
                )
            else:
                raise

        text_parts: list[str] = []
        thought_parts: list[str] = []
        saw_thought_step = False
        steps = resp.get("steps") or resp.get("outputs") or []
        for step in steps:
            stype = step.get("type")
            if stype == "thought":
                saw_thought_step = True
                for blk in step.get("summary") or []:
                    if isinstance(blk, dict) and blk.get("type") == "text" and blk.get("text"):
                        thought_parts.append(blk["text"])
            elif stype == "model_output":
                for blk in step.get("content") or []:
                    if isinstance(blk, dict) and blk.get("type") == "text" and blk.get("text"):
                        text_parts.append(blk["text"])
            elif stype == "text" and step.get("text"):
                text_parts.append(step["text"])

        if not text_parts and resp.get("output_text"):
            text_parts.append(str(resp["output_text"]))

        if thought_parts:
            channel = "summarized_cot"
        elif saw_thought_step:
            channel = "hidden"
        else:
            channel = "none"

        reasons = [resp.get("finish_reason"), *(s.get("finish_reason") for s in reversed(steps)), resp.get("status")]
        reasons = [r for r in reasons if isinstance(r, str) and r]
        limit = next((r for r in reasons if r.lower() in ("max_tokens", "max_output_tokens", "length", "incomplete")), None)
        return {
            "text": "".join(text_parts),
            "reasoning": "\n".join(thought_parts),
            "trace_channel": channel,
            "finish_reason": limit or next(iter(reasons), None),
            "truncated": limit is not None,
            "thinking_config": {k: v for k, v in gen_cfg.items() if k.startswith("thinking_")},
            "steps": resp.get("steps", []),
            "usage": resp.get("usage"),
        }

    @classmethod
    def discover(cls) -> tuple[str | None, list[str]]:
        key = os.environ.get("GEMINI_API_KEY") or os.environ["GOOGLE_API_KEY"]
        resp = B._http("GET", f"{cls.base}/models?pageSize=100", {"x-goog-api-key": key})
        ids = [m["name"].removeprefix("models/") for m in resp.get("models", []) if m.get("name")]
        candidates = [
            i
            for i in ids
            if i.startswith("gemini-")
            and not re.search(r"embed|imagen|veo|tts|audio|live|aqa|vision|robotics|nano", i)
        ]

        def rank(model_id: str) -> tuple[float, int, str]:
            m = re.match(r"^gemini-(\d+(?:\.\d+)?)", model_id)
            ver = float(m.group(1)) if m else -1.0
            tier_bonus = 2 if ("pro" in model_id or "hydrogen" in model_id or "neon" in model_id) else (1 if "flash" in model_id else 0)
            return (ver, tier_bonus, model_id)

        candidates.sort(key=rank, reverse=True)
        return (candidates[0] if candidates else None), candidates
