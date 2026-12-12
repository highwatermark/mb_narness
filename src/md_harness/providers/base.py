"""Base provider protocol, stdlib HTTP client, and exponential backoff with full jitter."""
from __future__ import annotations

import asyncio
import json
import os
import random
import re
import time
import urllib.error
import urllib.request
from collections import Counter
from contextlib import nullcontext
from contextvars import ContextVar
from copy import deepcopy
from typing import Any, Literal

from md_harness.providers.pricing import estimate_cost_usd, extract_tokens, lookup_rate

RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504, 529}

def redact(message: str) -> str:
    """Remove credentials before truncating, printing or journaling provider errors."""
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GOOGLE_API_KEY", "GEMINI_API_KEY",
                 "XAI_API_KEY", "OPENROUTER_API_KEY", "LOCAL_LLM_API_KEY"):
        if value := os.environ.get(name):
            message = message.replace(value, "[redacted]")
    message = re.sub(r"(?:sk-|AIza)[A-Za-z0-9_-]+", "[redacted]", message)
    # Account identifiers are not credentials, but reports are committed and shared.
    return re.sub(r"\b(?:key_|org-|proj_)[A-Za-z0-9]{6,}", "[account id withheld]", message)


def is_permanent_quota_error(status: int, body: str) -> bool:
    return status == 402 or (status == 429 and bool(re.search(
        r"""(?:(?<![a-z0-9])limit(?:_value)?["']?\s*[:=]\s*["']?0(?![\d.])|free[\s_-]+tier|prepayment|"""
        r"""billing|insufficient_quota|credit balance)""", body, re.IGNORECASE)))


class APIError(Exception):
    def __init__(self, status: int, body: str):
        body = redact(body)
        super().__init__(f"HTTP {status}: {body[:400]}")
        self.status = status
        self.body = body
        self.model_id: str | None = None

    def rejection_receipt(self) -> dict[str, Any] | None:
        error = _error_fields(self.body)
        if not isinstance(error.get("message"), str):
            return None
        return {"status": self.status, "model": self.model_id, "code": error.get("code"), "message": redact(error["message"])}


def _error_fields(body: str) -> dict[str, Any]:
    try:
        data = json.loads(body)
    except ValueError:
        return {}
    fields = data.get("error") if isinstance(data, dict) else None
    return fields if isinstance(fields, dict) else {}


def request_rejection_kind(status: int, body: str) -> Literal["provider_policy", "provider_blocked"] | None:
    """Distinguish an explicit policy reason from an unexplained provider block."""
    if status != 400:
        return None
    error = _error_fields(body)
    message = str(error.get("message", "")).strip().lower()
    if error.get("code") == "invalid_prompt" and "usage policy" in message:
        return "provider_policy"
    if (error.get("type") == "invalid_request_error" and error.get("code") == "invalid_response"
            and message.rstrip(".") == "request blocked"):
        return "provider_blocked"
    return None


def is_prompt_policy_rejection(status: int, body: str) -> bool:
    return request_rejection_kind(status, body) == "provider_policy"


def provider_reasoning(response: dict[str, Any], model_id: str) -> str:
    """Read the native reasoning field. Older compatible adapters merged it with inline text."""
    if "provider_reasoning" in response:
        return response["provider_reasoning"] or ""
    if model_id.partition("/")[0] in ("open", "local", "xai"):
        return ""
    return response.get("reasoning") or ""


def _http(method: str, url: str, headers: dict[str, str], payload: Any = None, timeout: int = 240) -> Any:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"content-type": "application/json"},
    )
    for name, value in headers.items():
        # urllib copies ordinary headers to redirects, including to a different origin.
        if name.lower() in {"authorization", "x-api-key", "x-goog-api-key"}:
            req.add_unredirected_header(name, value)
        else:
            req.add_header(name, value)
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
            if budget := run_budget.get():
                budget.http_attempts += 1
            return await asyncio.to_thread(fn, *args)
        except APIError as exc:
            if exc.status not in RETRY_STATUS or is_permanent_quota_error(exc.status, exc.body) or attempt == retries:
                raise
            last_err = exc
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            if attempt == retries:
                raise
            last_err = exc
        delay = random.uniform(0.0, min(cap, base * (2**attempt)))
        if log is not None:
            log.append({"retry": attempt + 1, "error": redact(str(last_err))[:200], "sleep_s": round(delay, 2)})
        await asyncio.sleep(delay)
    raise RuntimeError("Unreachable backoff state")


class BudgetExceeded(RuntimeError):
    pass


class ProviderUnavailable(RuntimeError):
    pass


class BudgetTracker:
    def __init__(self, max_budget_usd: float | None = None):
        self.max_budget_usd = max_budget_usd
        self.spent_usd = 0.0
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.lock = asyncio.Lock() if max_budget_usd is not None else None
        self.pricing_sources: dict[str, set[str]] = {}
        self.reasoning_fallbacks: Counter[str] = Counter()
        self.providers_disabled: dict[str, str] = {}
        self.unavailable_models: dict[str, str] = {}
        self.preflight_ok: set[str] = set()
        self.probing = False
        self.stop_reason: str | None = None
        self.provider_locks: dict[str, asyncio.Lock] = {}
        self.calls = self.http_attempts = 0

    def observe(self, model: str, response: dict[str, Any]) -> None:
        if source := response.get("rate_source"):
            self.pricing_sources.setdefault(model, set()).add(source)
        if mode := response.get("reasoning_fallback"):
            self.reasoning_fallbacks[mode] += 1
        if response.get("finish_reason") == "refusal":
            details = response.get("stop_details") or {}
            category = details.get("category") or ""
            words = set(re.findall(r"[a-z]+", category.lower()))
            if (words & {"account", "org", "organization", "organisation", "workspace"}
                    and words & {"flag", "flagged", "review", "risk", "suspended", "suspension", "restriction",
                                 "restricted", "enforcement", "banned", "disabled", "violation", "sanctioned"}):
                self.stop_reason = f"account-level refusal from {model} ({redact(category)})"

    def check_available(self) -> None:
        if self.stop_reason:
            raise ProviderUnavailable(self.stop_reason)
        if self.exceeded():
            raise BudgetExceeded(f"Estimated spend reached the ${self.max_budget_usd:.2f} cap")

    def add(self, prompt_tokens: int, completion_tokens: int, cost_usd: float) -> None:
        self.prompt_tokens += prompt_tokens
        self.completion_tokens += completion_tokens
        self.spent_usd += cost_usd

    def exceeded(self) -> bool:
        return self.max_budget_usd is not None and self.spent_usd >= self.max_budget_usd


# Child judge tasks inherit the trial-local ledger. Independent trials never share history.
trial_calls: ContextVar[list[dict[str, Any]] | None] = ContextVar("trial_calls", default=None)
run_budget: ContextVar[BudgetTracker | None] = ContextVar("run_budget", default=None)


def evaluator_output_limit(model_id: str) -> int:
    """Output allowance for rubric votes and auditor turns, including provider thinking."""
    return 1024 if model_id == "gemini/gemini-4-neon" else 300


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

    @property
    def evaluator_max_tokens(self) -> int:
        return evaluator_output_limit(self.id)

    def _rate_for_call(self) -> tuple[float, float, str]:
        return lookup_rate(f"{self.name}/{self.model}" if self.name == "replay" else self.id)

    async def chat(
        self,
        system: str,
        messages: list[dict[str, Any]],
        max_tokens: int = 1500,
        reasoning: bool = True,
    ) -> dict[str, Any]:
        """Execute one chat turn and return a uniform output dict."""
        budget = run_budget.get()
        # Serialize live dispatch per provider so concurrent subjects and judges see its first fatal error.
        guard = (budget.provider_locks.setdefault(self.name, asyncio.Lock())
                 if budget and not budget.lock and self.name not in ("mock", "replay") else nullcontext())
        async with self.sem, guard, (budget.lock if budget and budget.lock else nullcontext()):
            if budget:
                budget.check_available()
                unavailable = budget.providers_disabled.get(self.name) or budget.unavailable_models.get(self.id)
                if unavailable and not budget.probing:
                    raise ProviderUnavailable(f"provider_unavailable: {unavailable}")
                budget.calls += 1
            retry_log: list[dict[str, Any]] = []
            t0 = time.time()
            try:
                out = await self._chat(system, messages, max_tokens, reasoning, retry_log)
            except APIError as exc:
                exc.model_id = self.id
                if (budget and (not budget.probing or self.id in budget.preflight_ok)
                        and (exc.status in (401, 403) or is_permanent_quota_error(exc.status, exc.body))):
                    reason = f"{self.id} {exc}"[:400]
                    budget.providers_disabled.setdefault(self.name, reason)
                    if self.id in budget.preflight_ok:
                        budget.stop_reason = f"provider_unavailable: auth or billing failure after successful preflight: {reason}"
                    if not budget.probing:
                        raise ProviderUnavailable(budget.stop_reason or f"provider_unavailable: {reason}") from exc
                raise
            out.setdefault("trace_requested", reasoning)
            out.setdefault("trace_status", "returned_with_content" if provider_reasoning(out, self.id).strip()
                           else ("returned_empty" if out["trace_requested"] else "not_requested"))
            prompt_tok, comp_tok = extract_tokens(out.get("usage"), self.name)
            rate = self._rate_for_call()
            cost = 0.0 if self.name == "replay" else estimate_cost_usd(self.id, prompt_tok, comp_tok, rate)
            out.update(
                retries=out.get("retries", retry_log),
                rate_source=rate[2],
                latency_s=round(time.time() - t0, 3),
                tokens_prompt=prompt_tok,
                tokens_completion=comp_tok,
                cost_usd=cost,
            )
            if budget:
                budget.add(prompt_tok, comp_tok, cost)
                budget.observe(self.id, out)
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
