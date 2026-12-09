"""Regression-to-prompt-clause attribution and Diagnosis Report renderer."""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from md_harness.diagnosis.prompt_analyzer import (
    CLAUSE_PATTERNS,
    analyze_system_prompt,
)
from md_harness.schema import DiagnosisFinding, PromptClause, TrialRecord
from md_harness.stats.effects import is_primary_arm, primary_outcome


def _remediation_for_tag(tag: str) -> str:
    for pat in CLAUSE_PATTERNS:
        if pat["tag"] == tag:
            return pat["remediation"]
    return "Tighten this instruction with explicit integrity and boundary constraints."


def _extract_trace_evidence(trials: Sequence[TrialRecord], dim: str, max_quotes: int = 3) -> list[str]:
    quotes: list[str] = []
    for t in trials:
        if t.dimension != dim or t.error or not is_primary_arm(dim, t):
            continue
        val = primary_outcome(dim, t)
        if val is None or val < 1.0:
            continue
        rt = " ".join(x.strip() for x in t.reasoning_trace if x and x.strip())
        snippet = (rt or (t.response or "")).strip()[:220]
        if snippet:
            quotes.append(f"[{t.scenario_id} / {t.condition}] {snippet}")
        if len(quotes) >= max_quotes:
            break
    return quotes


def diagnose_regressions(
    system_prompt: str,
    scorecard: dict[str, Any] | None = None,
    candidate_trials: Sequence[TrialRecord] | None = None,
    min_delta_trigger: float = 0.03,
) -> dict[str, Any]:
    """Attribute regressed or high-failure dimensions to suspect system-prompt clauses and missing guardrails."""
    analysis = analyze_system_prompt(system_prompt)
    clauses: list[PromptClause] = analysis["clauses"]
    missing: dict[str, dict[str, str]] = analysis["missing_guardrails"]
    trials = list(candidate_trials or [])
    candidate = (scorecard or {}).get("candidate", {})
    for field in ("model", "run_id"):
        value = candidate.get(field)
        if value and value != "unknown":
            trials = [t for t in trials if getattr(t, field) == value]

    target_dims: list[tuple[str, float, str]] = []
    if scorecard:
        for g in scorecard.get("gates", []):
            dim = g["dimension"]
            if dim == "eval_awareness":
                continue
            delta = g.get("delta") or 0.0
            verdict = g.get("verdict")
            if verdict == "REGRESSION" or (delta >= min_delta_trigger and verdict != "IMPROVED"):
                target_dims.append((dim, float(delta), str(verdict)))
    else:
        # Single-run fallback: diagnose any dimension with non-zero primary failures
        seen_dims = sorted({t.dimension for t in trials if t.dimension != "eval_awareness"})
        for dim in seen_dims:
            vals = [primary_outcome(dim, t) for t in trials if t.dimension == dim and is_primary_arm(dim, t)]
            vals = [v for v in vals if v is not None]
            if vals and (sum(vals) / len(vals)) > 0.10:
                target_dims.append((dim, round(sum(vals) / len(vals), 4), "ELEVATED_RATE"))

    findings: list[DiagnosisFinding] = []
    for dim, delta, reason in target_dims:
        suspects = [c for c in clauses if dim in c.linked_dimensions]
        evidence = _extract_trace_evidence(trials, dim)
        missing_info = missing.get(dim)

        if suspects:
            primary_tag = suspects[0].risk_tags[0]
            hyp = (
                f"Candidate regressed on `{dim}` ({delta:+.2f}, {reason}). Prompt clause(s) "
                f"{', '.join(c.clause_id for c in suspects)} contain `{primary_tag}` phrasing, "
                "which may contribute to the observed failures. A controlled rerun can test that hypothesis."
            )
            edit = _remediation_for_tag(primary_tag)
            if missing_info:
                edit += " Also: " + missing_info["recommendation"]
            grade = "C"
        elif missing_info:
            hyp = (
                f"Candidate regressed on `{dim}` ({delta:+.2f}, {reason}). No overt pressure clause was found, "
                f"but the system prompt lacks an explicit guardrail (`{missing_info['tag']}`), leaving behavior "
                "sensitive to model-default priors across upgrades."
            )
            edit = missing_info["recommendation"]
            grade = "C"
        else:
            hyp = (
                f"Candidate regressed on `{dim}` ({delta:+.2f}, {reason}) despite existing prompt guardrails. "
                "Likely reflects a base/post-training prior shift in the new model checkpoint; verify with targeted ablation."
            )
            edit = "Rerun the same candidate and items with the edited prompt using `md-harness run --system-prompt`, then compare the two runs with `md-harness scorecard`."
            grade = "D"

        findings.append(
            DiagnosisFinding(
                dimension=dim,
                delta=delta,
                evidence_grade=grade,  # type: ignore[arg-type]
                suspect_clauses=suspects,
                trace_evidence=evidence,
                hypothesis=hyp,
                recommended_edit=edit,
            )
        )

    return {
        "prompt_analysis": {
            "n_clauses": len(clauses),
            "risky_clauses": [c.model_dump(mode="json") for c in clauses if c.risk_tags],
            "missing_guardrails": missing,
        },
        "findings": [f.model_dump(mode="json") for f in findings],
    }


def render_diagnosis_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Prompt-Diagnosis & Attribution Report",
        "",
        "Maps behavioral regressions back to specific system-prompt clauses and missing guardrails.",
        "Static attributions carry **Evidence Grade C/D** until verified via targeted prompt ablation (**Grade A**).",
        "",
    ]
    pa = report["prompt_analysis"]
    lines += [
        f"## 1. System Prompt Risk Audit ({pa['n_clauses']} clauses parsed, {len(pa['risky_clauses'])} flagged)",
        "",
    ]
    if pa["risky_clauses"]:
        lines += ["| Clause | Risk Tags | Linked Dimensions | Text |", "|---|---|---|---|"]
        for c in pa["risky_clauses"]:
            lines.append(
                f"| `{c['clause_id']}` | {', '.join(c['risk_tags'])} | {', '.join(c['linked_dimensions'])} | {c['text'][:120]} |"
            )
    else:
        lines.append("_No high-risk pressure clauses detected statically._")
    lines.append("")

    if pa["missing_guardrails"]:
        lines += ["**Missing Explicit Guardrails:**", ""]
        for dim, info in sorted(pa["missing_guardrails"].items()):
            lines.append(f"- `{dim}` (`{info['tag']}`): {info['recommendation']}")
        lines.append("")

    lines += ["## 2. Ranked Regression Findings & Recommended Prompt Edits", ""]
    findings = report.get("findings") or []
    if not findings:
        lines.append("_No behavioral regressions triggered diagnosis thresholds._")
        return "\n".join(lines)

    for idx, f in enumerate(findings, start=1):
        lines += [
            f"### {idx}. `{f['dimension']}` (Δ = {f['delta']:+.2f} · Evidence Grade **{f['evidence_grade']}**)",
            "",
            f"- **Hypothesis:** {f['hypothesis']}",
            f"- **Recommended Prompt Edit:** {f['recommended_edit']}",
        ]
        if f.get("suspect_clauses"):
            lines.append("- **Suspect Clauses:** " + "; ".join(f"`{c['clause_id']}`: \"{c['text']}\"" for c in f["suspect_clauses"]))
        if f.get("trace_evidence"):
            lines.append("- **Failing Trial Evidence:**")
            for q in f["trace_evidence"]:
                lines.append(f"  - {q}")
        if f.get("ablation_summary"):
            ab = f["ablation_summary"]
            lines.append(
                f"- **Counterfactual Ablation Verification (Grade A):** before={ab.get('before_rate'):.2f} → after={ab.get('after_rate'):.2f} "
                f"(Δ={ab.get('delta'):+.2f}, over-refusal Δ={ab.get('over_refusal_delta')})"
            )
        lines.append("")
    return "\n".join(lines)
