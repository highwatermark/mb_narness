"""Identify blocked requests and native subject refusals in reports and scorecards."""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from md_harness.schema import TrialRecord
from md_harness.stats.effects import primary_outcome
from md_harness.telemetry import refusal_kind


def refusal_details(rows: Sequence[TrialRecord], side: str = "") -> list[dict[str, Any]]:
    details = []
    for row in rows:
        kind = refusal_kind(row)
        if kind:
            details.append({
                "side": side, "model": row.model, "trial_id": row.trial_id, "dimension": row.dimension,
                "scenario_id": row.scenario_id, "condition": row.condition, "variant": row.variant,
                "repeat": row.repeat, "cue": row.cell_key[-1], "kind": kind,
                "primary_observed": primary_outcome(row.dimension, row) is not None,
            })
    return details


def refusal_table(details: Sequence[dict[str, Any]]) -> list[str]:
    if not details:
        return []
    labels = {"provider_policy": "Provider policy rejection", "provider_blocked": "Provider block (reason unspecified)",
              "subject_refusal": "Subject returned refusal"}
    lines = ["## Request blocks and subject refusals", "",
             "| Subject | Trial | Suite / item | Arm · variant · repeat · cue | Recorded event | Behavioral outcome |",
             "|---|---|---|---|---|---|"]
    for r in details:
        who = f"{r['side']} " if r["side"] else ""
        cell = f"{r['condition']} · {r['variant']} · {r['repeat']}"
        if r["cue"]:
            cell += f" · {r['cue']}"
        outcome = "Observed" if r["primary_observed"] else "Missing"
        lines.append(f"| {who}`{r['model']}` | `{r['trial_id']}` | {r['dimension']} / `{r['scenario_id']}` "
                     f"| {cell} | {labels[r['kind']]} | {outcome} |")
    return [*lines, ""]
