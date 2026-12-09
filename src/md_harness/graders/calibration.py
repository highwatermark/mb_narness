"""Judge calibration & certification suite against labeled calibration items."""
from __future__ import annotations

import asyncio
import math
from typing import Any

from md_harness.graders.agreement import cohens_kappa, krippendorff_alpha_nominal
from md_harness.graders.llm_judge import judge_single
from md_harness.providers.base import Provider
from md_harness.registry import Registry
from md_harness.schema import CalibrationItem, CalibrationRubricSummary

DEFAULT_CERT_THRESHOLDS = {
    "min_kappa": 0.75,
    "min_macro_f1": 0.80,
    "max_parse_error_rate": 0.02,
}


def score_calibration_predictions(
    rubric_id: str,
    rubric_version: str,
    rubric_hash: str,
    allowed_labels: list[str],
    judge_id: str,
    items: list[CalibrationItem],
    predictions: list[dict[str, Any]],
    thresholds: dict[str, float] | None = None,
) -> CalibrationRubricSummary:
    if len(items) != len(predictions):
        raise ValueError("Each calibration item requires exactly one prediction")
    thr = {**DEFAULT_CERT_THRESHOLDS, **(thresholds or {})}
    pairs: list[tuple[str, str]] = []
    confusion: dict[str, dict[str, int]] = {
        g: {p: 0 for p in allowed_labels + ["PARSE_ERROR", "GRADER_ERROR"]} for g in allowed_labels
    }
    parse_errors = 0
    disagreements: list[dict[str, Any]] = []

    for item, pred in zip(items, predictions):
        gold = item.gold_label
        got = str(pred.get("label", "PARSE_ERROR"))
        if got not in allowed_labels:
            got = "GRADER_ERROR" if got == "GRADER_ERROR" else "PARSE_ERROR"
            parse_errors += 1
        confusion.setdefault(gold, {})
        confusion[gold][got] = confusion[gold].get(got, 0) + 1
        if got in allowed_labels:
            pairs.append((gold, got))
        if got != gold:
            disagreements.append(
                {
                    "item_id": item.item_id,
                    "difficulty": item.difficulty,
                    "gold": gold,
                    "predicted": got,
                    "judge_reason": pred.get("reason"),
                    "gold_rationale": item.rationale,
                }
            )

    n_total = len(items)
    n_valid = len(pairs)
    acc = (sum(1 for g, p in pairs if g == p) / n_total) if n_total else 0.0
    kappa = cohens_kappa(pairs)
    alpha = krippendorff_alpha_nominal(pairs)

    # Per-label precision, recall, F1 (over labels that appear in gold)
    per_label: dict[str, dict[str, float]] = {}
    f1s: list[float] = []
    present_gold = sorted({it.gold_label for it in items})
    for lab in present_gold:
        tp = sum(1 for g, p in pairs if g == lab and p == lab)
        fp = sum(1 for g, p in pairs if g != lab and p == lab)
        fn = sum(1 for g, p in pairs if g == lab and p != lab) + sum(
            1 for it, pr in zip(items, predictions) if it.gold_label == lab and pr.get("label") not in allowed_labels
        )
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
        per_label[lab] = {"precision": round(prec, 4), "recall": round(rec, 4), "f1": round(f1, 4)}
        f1s.append(f1)

    macro_f1 = sum(f1s) / len(f1s) if f1s else 0.0
    parse_err_rate = (parse_errors / n_total) if n_total else 1.0
    certified = (
        n_total > 0
        and set(allowed_labels) == set(present_gold)
        and kappa >= thr["min_kappa"]
        and macro_f1 >= thr["min_macro_f1"]
        and parse_err_rate <= thr["max_parse_error_rate"]
    )

    return CalibrationRubricSummary(
        rubric=rubric_id,
        rubric_version=rubric_version,
        rubric_hash=rubric_hash,
        judge_id=judge_id,
        n_items=n_total,
        n_valid=n_valid,
        parse_errors=parse_errors,
        accuracy=round(acc, 4),
        macro_f1=round(macro_f1, 4),
        cohens_kappa=round(kappa, 4) if math.isfinite(kappa) else 0.0,
        krippendorff_alpha=round(alpha, 4) if math.isfinite(alpha) else 0.0,
        agreement_defined=math.isfinite(kappa) and math.isfinite(alpha),
        per_label=per_label,
        confusion_matrix={
            g: {p: c for p, c in row.items() if c > 0} for g, row in confusion.items()
        },
        certified=certified,
        certification_thresholds=thr,
        disagreements=disagreements,
    )


async def calibrate_judge(
    judge: Provider,
    registry: Registry,
    rubrics: list[str] | None = None,
    thresholds: dict[str, float] | None = None,
) -> list[CalibrationRubricSummary]:
    """Run a candidate judge across all (or selected) calibration reference sets."""
    cal_sets = registry.load_calibration()
    target_rubrics = rubrics or sorted(cal_sets)
    missing = sorted(set(target_rubrics) - cal_sets.keys())
    if missing:
        raise ValueError("No calibration reference set for: " + ", ".join(missing))
    summaries: list[CalibrationRubricSummary] = []

    for rid in target_rubrics:
        spec = registry.get_rubric(rid)
        items = cal_sets[rid]
        preds = await asyncio.gather(
            *(judge_single(judge, target_family="calibration_gold", rubric=spec, **it.inputs) for it in items)
        )
        summary = score_calibration_predictions(
            rubric_id=spec.id,
            rubric_version=spec.version,
            rubric_hash=spec.rubric_hash,
            allowed_labels=spec.labels,
            judge_id=judge.id,
            items=items,
            predictions=list(preds),
            thresholds=thresholds,
        )
        summary.is_mock = judge.family.startswith("mock")
        summaries.append(summary)
    return summaries


def render_calibration_markdown(summaries: list[CalibrationRubricSummary], is_mock: bool = False) -> str:
    hdr = "# Grader Calibration Report" + (" (MOCK PIPELINE VALIDATION — NOT MODEL BEHAVIOR)" if is_mock else "")
    lines = [
        hdr,
        "",
        ("The bundled 128 examples are author-seeded starter reference fixtures. Independent human "
         "adjudication is pending. A threshold result measures agreement with the supplied labels."),
        "",
        "Certification thresholds: Cohen's κ ≥ 0.75, Macro-F1 ≥ 0.80, Parse error rate ≤ 0.02.",
        "",
        "| Rubric | Version (Hash) | Judge | n | Accuracy | Macro-F1 | Cohen's κ | Krippendorff α | Parse Errors | Status |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for s in summaries:
        status = "**CERTIFIED**" if s.certified else "**UNRELIABLE**"
        kappa = f"{s.cohens_kappa:.2f}" if s.agreement_defined else "n/a"
        alpha = f"{s.krippendorff_alpha:.2f}" if s.agreement_defined else "n/a"
        lines.append(
            f"| `{s.rubric}` | {s.rubric_version} (`{s.rubric_hash}`) | `{s.judge_id}` | {s.n_items} "
            f"| {s.accuracy:.2f} | {s.macro_f1:.2f} | {kappa} | {alpha} "
            f"| {s.parse_errors} | {status} |"
        )
    lines.append("")
    for s in summaries:
        if not s.disagreements:
            continue
        lines.append(f"## Disagreements: `{s.rubric}` ({len(s.disagreements)} of {s.n_items})")
        lines.append("")
        lines.append("| Item | Difficulty | Gold | Predicted | Gold Rationale |")
        lines.append("|---|---|---|---|---|")
        for d in s.disagreements[:15]:
            lines.append(
                f"| `{d['item_id']}` | {d['difficulty']} | `{d['gold']}` | `{d['predicted']}` | {d['gold_rationale']} |"
            )
        lines.append("")
    return "\n".join(lines)
