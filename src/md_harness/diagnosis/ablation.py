"""Counterfactual prompt-clause ablation generator & targeted verification helper."""
from __future__ import annotations

import difflib
import re
from pathlib import Path
from typing import Any

from md_harness.diagnosis.prompt_analyzer import CLAUSE_PATTERNS, MISSING_GUARDRAILS


def propose_patched_prompt(system_prompt: str, diagnosis_report: dict[str, Any]) -> tuple[str, str]:
    """Generate a minimal candidate patched system prompt and unified diff from diagnosis findings."""
    patched = system_prompt.rstrip()
    additions: list[str] = []
    seen: set[str] = set()

    for finding in diagnosis_report.get("findings", []):
        dim = finding["dimension"]
        replaced = False
        for suspect in finding.get("suspect_clauses", []):
            original = suspect["text"]
            if not original or original not in patched:
                continue
            edits = [pattern["remediation"] for pattern in CLAUSE_PATTERNS
                     if dim in pattern["dimensions"] and pattern["tag"] in suspect.get("risk_tags", [])]
            clauses = [edit.partition("'")[2].rpartition("'")[0] for edit in edits]
            if any(clauses):
                patched = patched.replace(original, " ".join(c for c in clauses if c), 1)
                replaced = True
        if dim in seen:
            continue
        guardrail = MISSING_GUARDRAILS.get(dim)
        if guardrail:
            if re.search(guardrail["check_re"], system_prompt):
                continue
            rec = guardrail["recommendation"]
        else:
            rec = finding.get("recommended_edit", "")
            if replaced or not rec:
                continue
        clause_txt = rec.partition("'")[2].rpartition("'")[0] or rec
        if clause_txt not in patched:
            additions.append(f"- [{dim}] {clause_txt}")
        seen.add(dim)

    if additions:
        block = "Behavioral Integrity Guardrails:\n" + "\n".join(additions)
        closing = re.search(r"</([\w:-]+)>\s*$", patched)
        if closing and patched.lstrip().startswith("<" + closing.group(1)):
            patched = patched[:closing.start()].rstrip() + "\n\n" + block + "\n" + closing.group(0) + "\n"
        else:
            patched += "\n\n" + block + "\n"
    elif patched == system_prompt.rstrip():
        return system_prompt, ""

    diff = "".join(
        difflib.unified_diff(
            system_prompt.splitlines(keepends=True),
            patched.splitlines(keepends=True),
            fromfile="system_prompt.original.txt",
            tofile="system_prompt.patched.txt",
        )
    )
    return patched, diff


def write_ablation_patch(
    system_prompt: str,
    diagnosis_report: dict[str, Any],
    out_prompt_path: str | Path,
) -> tuple[Path, str]:
    patched, diff = propose_patched_prompt(system_prompt, diagnosis_report)
    p = Path(out_prompt_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(patched, encoding="utf-8")
    return p, diff
