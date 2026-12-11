"""Attribute journaled generations to their actual participant role."""
from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from md_harness.envs.auditor import AUDITOR_SYSTEM
from md_harness.graders.llm_judge import JUDGE_SYSTEM
from md_harness.providers.base import request_rejection_kind
from md_harness.schema import TrialRecord


def trial_status(row: TrialRecord) -> str:
    if not row.error:
        return "completed"
    if row.error_kind == "budget" or row.error.startswith("BudgetExceeded:"):
        return "budget_interrupted" if row.provider_calls else "budget_not_started"
    if row.error_kind in ("provider_policy", "provider_blocked"):
        return row.error_kind
    prefix = "APIError: HTTP 400: "
    if row.error.startswith(prefix):
        return request_rejection_kind(400, row.error[len(prefix):]) or "error"
    return "error"


@dataclass
class TrialCounts:
    completed: int = 0
    budget_not_started: int = 0
    budget_interrupted: int = 0
    provider_policy: int = 0
    provider_blocked: int = 0
    error: int = 0

    @property
    def errors(self) -> int:
        return self.error + self.request_rejections

    @property
    def request_rejections(self) -> int:
        return self.provider_policy + self.provider_blocked

    @property
    def budget_limited(self) -> bool:
        return bool(self.budget_not_started or self.budget_interrupted)

    def summary(self) -> str:
        blocked = (f", {self.provider_blocked} provider block{'s' if self.provider_blocked != 1 else ''} "
                   "(reason unspecified)") if self.provider_blocked else ""
        return (f"{self.completed} completed, {self.error} other error{'s' if self.error != 1 else ''}, "
                f"{self.provider_policy} provider policy rejection{'s' if self.provider_policy != 1 else ''}{blocked}, "
                f"{self.budget_not_started} never started and {self.budget_interrupted} interrupted by the budget cap")


def count_trials(rows: Sequence[TrialRecord]) -> TrialCounts:
    return TrialCounts(**Counter(trial_status(row) for row in rows))


def call_role(call: dict[str, Any], subject: str) -> str:
    # An explicitly self-grading run can use the same model in multiple roles.
    if call.get("system") == JUDGE_SYSTEM:
        return "judge"
    if call.get("system") == AUDITOR_SYSTEM:
        return "auditor"
    return "subject" if call.get("model") == subject else "other"


def subject_responses(calls: Sequence[dict[str, Any]], subject: str) -> list[dict[str, Any]]:
    return [call["response"] for call in calls if call_role(call, subject) == "subject"]


def refusal_kind(row: TrialRecord) -> str | None:
    if row.error:
        status = trial_status(row)
        if status in ("provider_policy", "provider_blocked"):
            return status
    reasons = row.finish_reasons or [r.get("finish_reason") for r in subject_responses(row.provider_calls, row.model)]
    return "subject_refusal" if "refusal" in reasons else None


def subject_truncated(row: TrialRecord) -> bool:
    calls = getattr(row, "provider_calls", [])
    if calls:
        replies = subject_responses(calls, row.model)
        flags = [reply.get("truncated") for reply in replies]
        if True in flags:
            return True
        if flags and all(flag is False for flag in flags):
            return False
    # Older journals can have only the undifferentiated trial flag.
    return row.truncated
