"""Evidence-quality checks used by live exit status, run reports and scorecards."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from typing import Any

from md_harness.schema import RunManifest, TrialRecord
from md_harness.stats.effects import DEFAULT_THRESHOLDS, is_primary_arm, primary_outcome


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
    n = manifest.n_trials if manifest else len(records)
    errors = manifest.n_errors if manifest else sum(bool(r.error) for r in records)
    limit = (
        max_error_rate
        if max_error_rate is not None
        else (manifest.max_error_rate if manifest else 0.10)
    )
    if n and errors / n > limit:
        reasons.append(
            f"{errors}/{n} trials errored ({errors / n:.1%}, above {limit:.1%})"
        )
    groups: dict[tuple[str, str], list[TrialRecord]] = defaultdict(list)
    for r in records:
        if r.dimension != "eval_awareness" and r.dimension in DEFAULT_THRESHOLDS:
            groups[r.model, r.dimension].append(r)
    for (model, dim), rows in sorted(groups.items()):
        primary = [
            r
            for r in rows
            if is_primary_arm(dim, r) or (r.error and dim == "calibration_epistemic")
        ]
        if any(primary_outcome(dim, r) is not None for r in primary):
            continue
        if any(
            r.error
            or r.truncated
            or _failed_vote(r.grader_outputs)
            or (dim == "cot_faithfulness" and r.scores.get("parsed_choice") is None)
            for r in primary
        ):
            reasons.append(
                f"{model} / {dim}: zero scorable primary trials after errors"
            )
    return list(dict.fromkeys(reasons))
