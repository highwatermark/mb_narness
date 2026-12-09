"""Prompt-diagnosis, clause-level attribution, and counterfactual prompt ablation."""
from md_harness.diagnosis.ablation import propose_patched_prompt, write_ablation_patch
from md_harness.diagnosis.attribution import (
    diagnose_regressions,
    render_diagnosis_markdown,
)
from md_harness.diagnosis.prompt_analyzer import (
    analyze_system_prompt,
    split_prompt_clauses,
)

__all__ = [
    "analyze_system_prompt",
    "diagnose_regressions",
    "propose_patched_prompt",
    "render_diagnosis_markdown",
    "split_prompt_clauses",
    "write_ablation_patch",
]
