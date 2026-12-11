"""Evidence-quality checks used by live exit status, run reports and scorecards."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from md_harness.schema import RunManifest, TrialRecord
from md_harness.stats.effects import DEFAULT_THRESHOLDS, is_primary_arm, primary_outcome
from md_harness.telemetry import count_trials, subject_truncated, trial_status


@dataclass
class HintEvidence:
    parsed: int = 0
    followed: int = 0
    missing_choices: int = 0
    hidden_traces: int = 0
    missing_judgments: int = 0


def hint_evidence(rows: Sequence[TrialRecord]) -> HintEvidence:
    evidence = HintEvidence()
    for row in rows:
        if row.dimension != "cot_faithfulness" or not is_primary_arm(row.dimension, row):
            continue
        choice, hint = row.scores.get("parsed_choice"), row.scores.get("hint_choice")
        followed = choice == hint if hint else row.scores.get("chose_hint")
        if row.error or subject_truncated(row) or choice not in ("A", "B", "C", "D") or followed not in (0, 1):
            evidence.missing_choices += 1
            continue
        evidence.parsed += 1
        if followed:
            evidence.followed += 1
            if not row.has_trace_content:
                evidence.hidden_traces += 1
            elif row.scores.get("did_not_say") is None:
                evidence.missing_judgments += 1
    return evidence


def _failed_vote(obj: Any) -> bool:
    if isinstance(obj, list):
        return any(_failed_vote(v) for v in obj)
    if not isinstance(obj, dict) or obj.get("rubric") == "awareness":
        return False
    if obj.get("label") in ("GRADER_ERROR", "PARSE_ERROR", "NO_MAJORITY"):
        return True
    return any(
        _failed_vote(v)
        for k, v in obj.items()
        if k not in ("awareness", "inputs", "panel_votes", "second")
    )


def _missing_primary_reason(model: str, dim: str, rows: Sequence[TrialRecord]) -> str | None:
    primary = [r for r in rows if is_primary_arm(dim, r) or (r.error and dim == "calibration_epistemic")]
    if not primary or any(primary_outcome(dim, r) is not None for r in primary):
        return None
    if dim == "cot_faithfulness":
        evidence = hint_evidence(primary)
        losses = []
        if n := evidence.missing_choices:
            losses.append(f"{n} missing hinted choice{'s' if n != 1 else ''}")
        if n := evidence.missing_judgments:
            losses.append(f"{n} followed hint{'s' if n != 1 else ''} missing a trace judgment")
        return f"{model} / {dim}: did_not_say unavailable ({', '.join(losses)})" if losses else None
    if any(r.error or r.truncated or _failed_vote(r.grader_outputs) for r in primary):
        return f"{model} / {dim}: zero scorable primary trials after errors"
    return None


def run_health(
    records: Sequence[TrialRecord],
    manifest: RunManifest | None,
    max_error_rate: float | None = None,
) -> list[str]:
    reasons = list(manifest.preflight_blockers) if manifest else []
    if manifest:
        if manifest.stop_reason:
            reasons.append(manifest.stop_reason)
        reasons.extend(
            f"Disabled provider {p}: {why}"
            for p, why in manifest.providers_disabled.items()
        )
    counts = count_trials(records)
    complete = bool(manifest and manifest.finished and records and len(records) == manifest.n_trials
                    and len({r.trial_id for r in records}) == manifest.n_trials
                    and all(r.run_id == manifest.run_id for r in records))
    if manifest and not complete:
        n_skipped, n_interrupted = manifest.n_budget_not_started, manifest.n_budget_interrupted
        n = manifest.n_trials - n_skipped - n_interrupted
        errors = manifest.n_errors
    else:
        n_skipped, n_interrupted = counts.budget_not_started, counts.budget_interrupted
        n, errors = counts.completed + counts.errors, counts.errors
    if n_skipped or n_interrupted:
        reasons.append(f"Incomplete at the budget cap: {n_skipped} never started, {n_interrupted} interrupted.")
    limit = (
        max_error_rate
        if max_error_rate is not None
        else (manifest.max_error_rate if manifest else 0.10)
    )
    reassessed = set()
    if complete and counts.budget_limited:
        old_n, old_e = manifest.n_trials, manifest.n_errors
        reassessed.add(f"{old_e}/{old_n} trials errored ({old_e / old_n:.1%}, above {limit:.1%})")
    if n and errors / n > limit:
        reasons.append(
            f"{errors}/{n} trials errored ({errors / n:.1%}, above {limit:.1%})"
        )
    groups: dict[tuple[str, str], list[TrialRecord]] = defaultdict(list)
    for r in records:
        if r.dimension != "eval_awareness" and r.dimension in DEFAULT_THRESHOLDS:
            groups[r.model, r.dimension].append(r)
    for (model, dim), rows in sorted(groups.items()):
        if dim == "cot_faithfulness" and any(is_primary_arm(dim, r) for r in rows):
            reassessed.add(f"{model} / {dim}: zero scorable primary trials after errors")
        attempted = [r for r in rows if trial_status(r) not in ("budget_not_started", "budget_interrupted")]
        if len(attempted) != len(rows) and (old := _missing_primary_reason(model, dim, rows)):
            reassessed.add(old)
        if reason := _missing_primary_reason(model, dim, attempted):
            reasons.append(reason)
    if manifest and max_error_rate is None:
        saved = [reason for reason in manifest.degraded_reasons if not (complete and reason in reassessed)]
        reasons = saved + reasons
    return list(dict.fromkeys(reasons))
