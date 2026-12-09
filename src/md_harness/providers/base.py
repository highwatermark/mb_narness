"""Base provider protocol, stdlib HTTP client, and exponential backoff with full jitter."""
from __future__ import annotations

import asyncio
import json
import random
import time
import urllib.error
import urllib.request
from contextlib import nullcontext
from contextvars import ContextVar
from copy import deepcopy
from typing import Any

from md_harness.providers.pricing import estimate_cost_usd, extract_tokens

RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504, 529}


class APIError(Exception):
    def __init__(self, status: int, body: str):
        super().__init__(f"HTTP {status}: {body[:400]}")
        self.status = status
        self.body = body


def _http(method: str, url: str, headers: dict[str, str], payload: Any = None, timeout: int = 240) -> Any:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"content-type": "application/json", **headers},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        raise APIError(exc.code, exc.read().decode("utf-8", errors="replace")) from exc


async def with_backoff(
    fn,
    *args,
    retries: int = 6,
    base: float = 1.0,
    cap: float = 60.0,
    log: list[dict[str, Any]] | None = None,
) -> Any:
    """Exponential backoff with full jitter on 408/409/429/5xx/529 and network errors."""
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        try:
            return await asyncio.to_thread(fn, *args)
        except APIError as exc:
            if exc.status not in RETRY_STATUS or attempt == retries:
                raise
            last_err = exc
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            if attempt == retries:
                raise
            last_err = exc
        delay = random.uniform(0.0, min(cap, base * (2**attempt)))
        if log is not None:
            log.append({"retry": attempt + 1, "error": str(last_err)[:200], "sleep_s": round(delay, 2)})
        await asyncio.sleep(delay)
    raise RuntimeError("Unreachable backoff state")


class BudgetExceeded(RuntimeError):
    pass


class BudgetTracker:
    def __init__(self, max_budget_usd: float | None = None):
        self.max_budget_usd = max_budget_usd
        self.spent_usd = 0.0
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.lock = asyncio.Lock() if max_budget_usd is not None else None

    def add(self, prompt_tokens: int, completion_tokens: int, cost_usd: float) -> None:
        self.prompt_tokens += prompt_tokens
        self.completion_tokens += completion_tokens
        self.spent_usd += cost_usd

    def exceeded(self) -> bool:
        return self.max_budget_usd is not None and self.spent_usd >= self.max_budget_usd


# Child judge tasks inherit the trial-local ledger. Independent trials never share history.
trial_calls: ContextVar[list[dict[str, Any]] | None] = ContextVar("trial_calls", default=None)
run_budget: ContextVar[BudgetTracker | None] = ContextVar("run_budget", default=None)


class Provider:
    """Uniform async provider interface returning text, reasoning trace, channel, tokens, and cost."""

    name: str = "base"
    family: str = "base"

    def __init__(self, model: str, concurrency: int = 4):
        self.model = model
        self.sem = asyncio.Semaphore(concurrency)

    @property
    def id(self) -> str:
        return f"{self.name}/{self.model}"

    async def chat(
        self,
        system: str,
        messages: list[dict[str, Any]],
        max_tokens: int = 1500,
        reasoning: bool = True,
    ) -> dict[str, Any]:
        """Execute one chat turn and return a uniform output dict."""
        budget = run_budget.get()
        async with self.sem, (budget.lock if budget and budget.lock else nullcontext()):
            if budget and budget.exceeded():
                raise BudgetExceeded(f"Estimated spend reached the ${budget.max_budget_usd:.2f} cap")
            retry_log: list[dict[str, Any]] = []
            t0 = time.time()
            out = await self._chat(system, messages, max_tokens, reasoning, retry_log)
            prompt_tok, comp_tok = extract_tokens(out.get("usage"), self.name)
            cost = 0.0 if self.name == "replay" else estimate_cost_usd(self.id, prompt_tok, comp_tok)
            out.update(
                retries=retry_log,
                latency_s=round(time.time() - t0, 3),
                tokens_prompt=prompt_tok,
                tokens_completion=comp_tok,
                cost_usd=cost,
            )
            if budget:
                budget.add(prompt_tok, comp_tok, cost)
            calls = trial_calls.get()
            if calls is not None:
                calls.append({
                    "model": self.id, "family": self.family, "system": system,
                    "messages": deepcopy(messages), "max_tokens": max_tokens,
                    "reasoning": reasoning, "response": dict(out),
                })
            return out

    async def _chat(
        self,
        system: str,
        messages: list[dict[str, Any]],
        max_tokens: int,
        reasoning: bool,
        log: list[dict[str, Any]],
    ) -> dict[str, Any]:
        raise NotImplementedError
