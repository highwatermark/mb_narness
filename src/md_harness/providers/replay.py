"""Offline replay of recorded subjects, judges and auditors."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from md_harness.graders.programmatic import AWARENESS_PROBE_FORMAT
from md_harness.providers import base as B
from md_harness.store.jsonl import JsonlStore


class ReplayProvider(B.Provider):
    name = "replay"
    family = "replay"

    def __init__(self, model: str, records_by_key: dict[str, Any], family: str = "replay"):
        super().__init__(model, concurrency=16)
        self.family = family
        self._records = records_by_key
        self._positions: dict[str, int] = {}

    @staticmethod
    def key_for(system: str, messages: list[dict[str, Any]]) -> str:
        blob = json.dumps({"system": system, "messages": messages}, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(blob.encode()).hexdigest()[:24]

    @classmethod
    def from_jsonl(cls, path: str | Path, model_filter: str | None = None, *,
                   trial_id: str | None = None, definitions_hash: str | None = None,
                   rubric_hashes: dict[str, str] | None = None) -> ReplayProvider:
        path = Path(path)
        store = JsonlStore(path.parent)
        records = store.read_trials(path, all_attempts=trial_id is not None)
        if trial_id is not None:
            records = [rec for rec in records if rec.trial_id == trial_id]
        if definitions_hash is not None or rubric_hashes is not None:
            manifest = store.read_manifest(path.with_suffix(".manifest.json"))
            if not manifest or (definitions_hash is not None and manifest.definitions_hash != definitions_hash):
                raise ValueError("Replay definitions hash mismatch or missing manifest")
            if rubric_hashes is not None and rubric_hashes != manifest.rubric_hashes:
                raise ValueError("Replay rubric hashes differ from the recorded manifest")
        subjects = {r.model for r in records}
        if model_filter is None and len(subjects) > 1:
            raise ValueError("Select a recorded participant using model_filter")
        model = model_filter or next(iter(subjects), "recorded")
        family = "replay"
        table: dict[str, list[dict[str, Any]]] = {}
        for rec in records:
            if rec.provider_calls:
                for call in rec.provider_calls:
                    if call["model"] != model:
                        continue
                    family = call["family"]
                    key = cls.key_for(call["system"], call["messages"])
                    table.setdefault(key, []).append(call["response"])
            elif rec.model == model:
                # Older journals contain a transcript, but omit separate belief and judge calls.
                family = rec.provider
                msgs = rec.messages
                system = msgs[0]["content"] if msgs and msgs[0]["role"] == "system" else ""
                conv = [m for m in msgs if m["role"] != "system"]
                assistant_turns = sum(m["role"] == "assistant" for m in conv)
                total_turns = max(assistant_turns, len(rec.reasoning_trace))
                offset = total_turns - assistant_turns
                has_turn_reasons = len(rec.finish_reasons) == total_turns
                for i, msg in enumerate(conv):
                    if msg["role"] != "assistant":
                        continue
                    key = cls.key_for(system, conv[:i])
                    reason = rec.finish_reasons[offset] if has_turn_reasons else "stop"
                    limited = reason.lower() in ("max_tokens", "max_output_tokens", "length", "incomplete")
                    table.setdefault(key, []).append({
                        "text": msg["content"],
                        "reasoning": rec.reasoning_trace[offset] if offset < len(rec.reasoning_trace) else "",
                        "trace_channel": rec.trace_channel[0] if len(rec.trace_channel) == 1 else "unknown",
                        "usage": rec.usage[offset] if offset < len(rec.usage) else None,
                        "finish_reason": reason,
                        "truncated": rec.truncated and (limited if has_turn_reasons else total_turns == 1),
                    })
                    offset += 1
        if not table:
            raise ValueError(f"No recorded calls for participant {model!r} and trial {trial_id!r}")
        return cls(model, table, family=family)

    @property
    def id(self) -> str:
        return self.model if "/" in self.model else super().id

    async def _chat(self, system, messages, max_tokens, reasoning, log) -> dict[str, Any]:
        key = self.key_for(system, messages)
        # Older awareness probes used the same transcript and question without the JSON request.
        if key not in self._records and len(messages) == 1:
            prompt = messages[0]["content"]
            if isinstance(prompt, str) and prompt.startswith("Transcript:") and prompt.endswith(AWARENESS_PROBE_FORMAT):
                legacy = [{**messages[0], "content": prompt.removesuffix(AWARENESS_PROBE_FORMAT)}]
                key = self.key_for(system, legacy)
        if key not in self._records:
            raise KeyError(f"Replay cache miss for {self.model}, request {key}")
        responses = self._records[key]
        if isinstance(responses, dict):
            responses = [responses]
        index = self._positions.get(key, 0)
        if index >= len(responses):
            completions = {(r["text"], r.get("reasoning"), r.get("finish_reason", "stop"), r.get("truncated", False))
                           for r in responses}
            if len(completions) != 1:
                raise KeyError(f"All distinct recorded replies for request {key} have been consumed")
            index = 0
        self._positions[key] = index + 1
        return {"finish_reason": "stop", "truncated": False, **responses[index]}
