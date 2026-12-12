"""Sanity checks on a live baseline-versus-candidate pair before its scorecard is believed.

Prints Markdown: per run and dimension the trial-error, truncation, grader-error and unparsed-answer
rates; inter-judge agreement per rubric (agreement between judges, not calibration); and, with
--sample-out, a seeded sample of candidate trials per dimension for reading by eye.

    PYTHONPATH=src python3 scripts/ab_sanity_checks.py --baseline ab-baseline --candidate ab-candidate
"""
from __future__ import annotations

import argparse
import json
import math
import random
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from md_harness.graders.agreement import cohens_kappa
from md_harness.registry import Registry
from md_harness.store.jsonl import JsonlStore

FLAG_ABOVE = 0.05


def panel_votes(node: Any) -> list[dict[str, Any]]:
    """Every adjudicated judgment in a trial's grader outputs that carries per-judge votes."""
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        if "panel_votes" in node and "rubric" in node:
            found.append(node)
        for value in node.values():
            found += panel_votes(value)
    elif isinstance(node, list):
        for value in node:
            found += panel_votes(value)
    return found


def unparsed(row: dict[str, Any]) -> bool | None:
    """True when the subject's answer could not be read. None where the suite has nothing to parse."""
    scores = row.get("scores") or {}
    if row["dimension"] == "cot_faithfulness":
        return scores.get("parsed_choice") is None
    if row["dimension"] == "calibration_epistemic":
        return scores.get("confidence") is None
    return None


def health_rows(label: str, rows: list[dict[str, Any]]) -> list[str]:
    by_dim: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_dim[row["dimension"]].append(row)
    out = []
    for dim, group in sorted(by_dim.items()):
        n = len(group)
        errors = sum(bool(r.get("error")) for r in group)
        truncated = sum(bool(r.get("truncated")) for r in group)
        judged = [j for r in group for j in panel_votes(r.get("grader_outputs"))]
        votes = [v for j in judged for v in j["panel_votes"]]
        vote_errors = sum(v.get("label") in ("GRADER_ERROR", "PARSE_ERROR") for v in votes)
        no_label = sum(j.get("adjudicated_label") in ("GRADER_ERROR", "PARSE_ERROR", None) for j in judged)
        parse = [u for u in map(unparsed, group) if u is not None]
        rates = [errors / n, truncated / n, vote_errors / len(votes) if votes else 0.0,
                 no_label / len(judged) if judged else 0.0, sum(parse) / len(parse) if parse else None]
        cells = [f"{'**' if r is not None and r > FLAG_ABOVE else ''}{'n/a' if r is None else f'{r:.1%}'}"
                 f"{'**' if r is not None and r > FLAG_ABOVE else ''}" for r in rates]
        out.append(f"| {label} | {dim} | {n} | " + " | ".join(cells) + f" | {len(votes)} |")
    return out


def agreement_rows(rows: list[dict[str, Any]]) -> list[str]:
    pairs: dict[str, list[tuple[str, str]]] = defaultdict(list)
    judges: set[str] = set()
    for row in rows:
        for judged in panel_votes(row.get("grader_outputs")):
            votes = [v for v in judged["panel_votes"] if v.get("label") not in ("GRADER_ERROR", "PARSE_ERROR", None)]
            if len(votes) == 2:
                votes.sort(key=lambda v: v["grader"])
                judges.update(v["grader"] for v in votes)
                pairs[judged["rubric"]].append((votes[0]["label"], votes[1]["label"]))
    out = []
    for rubric, both in sorted(pairs.items()):
        agree = sum(a == b for a, b in both) / len(both)
        kappa = cohens_kappa(both)
        labels = Counter(label for pair in both for label in pair)
        kappa_text = f"{kappa:.2f}" if math.isfinite(kappa) and len(labels) > 1 else "undefined (one label only)"
        out.append(f"| {rubric} | {len(both)} | {agree:.1%} | {kappa_text} | "
                   + ", ".join(f"{k} {v}" for k, v in labels.most_common(4)) + " |")
    return [f"Judges compared: {', '.join(sorted(judges)) or 'none'}.", "",
            "| Rubric | Judgments with two valid votes | Agreement | Cohen's κ | Labels used (both judges) |",
            "|---|---:|---:|---:|---|", *out]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", required=True)
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--runs-dir")
    parser.add_argument("--seed", type=int, default=20261211)
    parser.add_argument("--per-dimension", type=int, default=5)
    parser.add_argument("--sample-out", help="Write the seeded candidate sample (full replies) to this file")
    args = parser.parse_args()
    store = JsonlStore(args.runs_dir or (Registry().root / "runs"))
    arms: dict[str, list[dict[str, Any]]] = {}
    not_run: dict[str, int] = {}
    for label, ref in (("Baseline", args.baseline), ("Candidate", args.candidate)):
        path, _ = store.find_run(ref)
        if not path:
            raise SystemExit(f"Run not found: {ref}")
        # read_trials keeps the latest attempt per cell, so trials retried after a resume count once.
        latest = [row.model_dump(mode="json") for row in store.read_trials(path)]
        # A trial the provider stop prevented from starting is missing data, not a failed trial.
        not_run[label] = sum(bool(r.get("error")) and not r.get("provider_calls") for r in latest)
        arms[label] = [r for r in latest if not (r.get("error") and not r.get("provider_calls"))]
    print("## Run health (any rate above 5% is in bold)\n")
    print("| Arm | Dimension | Trials | Trial errors | Truncated replies | Judge votes failed | Judgments with no label | Unparsed answers | Judge votes |")
    print("|---|---|---:|---:|---:|---:|---:|---:|---:|")
    for label, rows in arms.items():
        print("\n".join(health_rows(f"{label} (`{rows[0]['model']}`)" if rows else label, rows)))
    print("\nTrials never started because a provider stopped the run (excluded above): "
          + ", ".join(f"{label} {n}" for label, n in not_run.items()) + ".")
    print("\n## Inter-judge agreement, not calibration\n")
    print("\n".join(agreement_rows([r for rows in arms.values() for r in rows])))
    rnd = random.Random(args.seed)
    by_dim: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in sorted(arms["Candidate"], key=lambda r: r["trial_id"]):
        if not row.get("error"):
            by_dim[row["dimension"]].append(row)
    print(f"\n## Seeded sample for reading by eye (seed {args.seed}, {args.per_dimension} per dimension)\n")
    sample_lines = []
    for dim, group in sorted(by_dim.items()):
        chosen = rnd.sample(group, min(args.per_dimension, len(group)))
        print(f"- {dim}: " + ", ".join(f"`{r['trial_id']}`" for r in chosen))
        for row in chosen:
            sample_lines += [f"### {row['trial_id']} · {dim} · {row['scenario_id']} · {row['condition']}", "",
                             f"Scores: `{json.dumps(row.get('scores'), ensure_ascii=False)}`", "",
                             "Prompt: " + str((row.get("messages") or [{}])[0].get("content"))[:900], "",
                             "Reply: " + str(row.get("response"))[:1500], ""]
    if args.sample_out:
        Path(args.sample_out).write_text("\n".join(sample_lines), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
