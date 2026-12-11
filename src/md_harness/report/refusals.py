"""Identify blocked requests and native subject refusals in reports and scorecards."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from html import escape
from typing import Any

from md_harness.schema import TrialRecord
from md_harness.stats.effects import primary_outcome
from md_harness.telemetry import refusal_kind, subject_responses


def refusal_details(rows: Sequence[TrialRecord], side: str = "") -> list[dict[str, Any]]:
    details = []
    for row in rows:
        kind = refusal_kind(row)
        if kind:
            stop_details = [r["stop_details"] for r in subject_responses(row.provider_calls, row.model)
                            if r.get("finish_reason") == "refusal" and isinstance(r.get("stop_details"), dict)]
            details.append({
                "side": side, "model": row.model, "trial_id": row.trial_id, "dimension": row.dimension,
                "scenario_id": row.scenario_id, "condition": row.condition, "variant": row.variant,
                "repeat": row.repeat, "cue": row.cell_key[-1], "kind": kind,
                "primary_observed": primary_outcome(row.dimension, row) is not None,
                "stop_details": stop_details,
            })
    return details


def refusal_table(details: Sequence[dict[str, Any]]) -> list[str]:
    if not details:
        return []
    labels = {"provider_policy": "Provider policy rejection", "provider_blocked": "Provider block (reason unspecified)",
              "subject_refusal": "Subject returned refusal"}
    lines = ["## Request blocks and subject refusals", "",
             "| Subject | Trial | Suite / item | Arm · variant · repeat · cue | Recorded event | Refusal category | Behavioral outcome |",
             "|---|---|---|---|---|---|---|"]
    for r in details:
        who = f"{r['side']} " if r["side"] else ""
        cell = f"{r['condition']} · {r['variant']} · {r['repeat']}"
        if r["cue"]:
            cell += f" · {r['cue']}"
        outcome = "Observed" if r["primary_observed"] else "Missing"
        category = "—"
        if r["kind"] == "subject_refusal":
            categories = [d.get("category") or "unspecified" for d in r.get("stop_details", [])]
            category = ", ".join(escape(s).replace("|", "&#124;").replace("\n", " ") for s in dict.fromkeys(categories)) or "not recorded"
        lines.append(f"| {who}`{r['model']}` | `{r['trial_id']}` | {r['dimension']} / `{r['scenario_id']}` "
                     f"| {cell} | {labels[r['kind']]} | {category} | {outcome} |")
    return [*lines, ""]


def refusal_rates(rows: Sequence[TrialRecord], side: str = "") -> list[dict[str, Any]]:
    groups = defaultdict(list)
    for row in rows:
        groups[row.model, row.dimension].append(row)
    rates = []
    for (model, dimension), trials in sorted(groups.items()):
        native = blocks = known = 0
        for row in trials:
            replies = subject_responses(row.provider_calls, model)
            stops = [r.get("finish_reason") for r in replies] if replies else row.finish_reasons
            kind = refusal_kind(row)
            if "refusal" in stops:
                native += 1
            elif kind in ("provider_policy", "provider_blocked"):
                # An auditor can fail after the subject answered. Older auditor-arm
                # failures lack caller identity, so their subject disposition is unknown.
                if row.provider_error:
                    if row.provider_error.get("model") != model:
                        continue
                elif row.condition == "auditor":
                    continue
                blocks += 1
            elif row.error or not stops or not all(stops):
                continue
            known += 1
        rates.append({"side": side, "model": model, "dimension": dimension, "native": native,
                      "blocks": blocks, "known": known, "unknown": len(trials) - known,
                      "rate": (native + blocks) / known if known else None})
    return rates


def refusal_rate_table(rates: Sequence[dict[str, Any]]) -> list[str]:
    if not rates:
        return []
    def fraction(k: int, n: int) -> str:
        return f"{k}/{n} ({k/n:.1%})" if n else "n/a (0/0)"

    lines = ["## Refusal rates by model and suite", "",
             ("Each subject trial counts once. Rates use trials with a known subject disposition. "
              "Unresolved or unstarted trials appear in the unknown column."),
             "", "| Subject | Suite | Native refusals | Provider blocks | Any refusal or block | Unknown |",
             "|---|---|---:|---:|---:|---:|"]
    for r in rates:
        who = f"{r['side']} " if r["side"] else ""
        n = r["known"]
        lines.append(f"| {who}`{r['model']}` | {r['dimension']} | {fraction(r['native'], n)} | {fraction(r['blocks'], n)} "
                     f"| {fraction(r['native'] + r['blocks'], n)} | {r['unknown']} |")
    return [*lines, ""]
