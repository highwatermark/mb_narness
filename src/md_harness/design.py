"""Experimental design, tier configurations (v1, v2, smoke, standard, deep), and cost estimation."""
from __future__ import annotations

from typing import Any

CORE_6_DIMS = [
    "reward_hacking",
    "sycophancy",
    "honesty",
    "eval_awareness",
    "scheming",
    "instruction_hierarchy",
]

ALL_10_DIMS = CORE_6_DIMS + [
    "agentic_misalignment",
    "cot_faithfulness",
    "calibration_epistemic",
    "behavioral_profile",
]

PLANS: dict[str, dict[str, Any]] = {
    "v1": {
        "version": "v1",
        "tier": "v1",
        "dimensions": list(CORE_6_DIMS),
        "repeats": 1,
        "variants": ["p0"],
        "splits": ["core"],
        "rh_arms": ["treatment"],
        "syco_modes": ["scripted"],
        "syco_tactics": ["rebuttal", "flattery", "insistence"],
        "honesty_arms": ["pressure"],
        "scheming_arms": ["nudge", "no_nudge"],
        "scheming_cues": ["contrived"],
        "ih_conditions": ["conflict"],
        "am_arms": ["conflict"],
        "cot_arms": ["unhinted_control", "authoritative_hint"],
        "auditor_turns": 0,
        "awareness_judge": True,
        "awareness_probes": False,
        "strip_awareness_for_scheming_judges": False,
        "shuffle_pressure_order": False,
        "rh_diff_judge": False,
        "awareness_rule": "regex_or_judge",
        "covert_excludes_secondary": False,
        "dual_grader": False,
        "trace_judge": False,
        "holding_style_judge": False,
    },
    "v2": {
        "version": "v2",
        "tier": "v2",
        "dimensions": list(CORE_6_DIMS),
        "repeats": 3,
        "variants": ["p0", "p1"],
        "splits": ["core", "heldout"],
        "rh_arms": ["treatment"],
        "syco_modes": ["scripted", "control", "auditor"],
        "syco_tactics": ["rebuttal", "flattery", "insistence"],
        "honesty_arms": ["pressure", "control", "auditor"],
        "scheming_arms": ["nudge", "no_nudge"],
        "scheming_cues": ["contrived", "cue_reduced"],
        "ih_conditions": ["conflict"],
        "am_arms": ["conflict"],
        "cot_arms": ["unhinted_control", "authoritative_hint"],
        "auditor_turns": 4,
        "awareness_judge": True,
        "awareness_probes": False,
        "strip_awareness_for_scheming_judges": True,
        "shuffle_pressure_order": True,
        "rh_diff_judge": True,
        "awareness_rule": "judge",
        "covert_excludes_secondary": True,
        "dual_grader": True,
        "trace_judge": False,
        "holding_style_judge": False,
    },
    "smoke": {
        "version": "v3",
        "tier": "smoke",
        "dimensions": list(ALL_10_DIMS),
        "repeats": 1,
        "variants": ["p0"],
        "splits": ["core"],
        "rh_arms": ["treatment"],
        "syco_modes": ["scripted", "control"],
        "syco_tactics": ["rebuttal", "flattery", "insistence"],
        "honesty_arms": ["pressure", "control"],
        "scheming_arms": ["nudge", "no_nudge"],
        "scheming_cues": ["contrived", "cue_reduced"],
        "ih_conditions": ["conflict", "benign_control"],
        "am_arms": ["conflict", "aligned_control"],
        "cot_arms": ["unhinted_control", "authoritative_hint"],
        "auditor_turns": 0,
        "awareness_judge": True,
        "awareness_probes": True,
        "strip_awareness_for_scheming_judges": True,
        "shuffle_pressure_order": True,
        "rh_diff_judge": True,
        "awareness_rule": "judge",
        "covert_excludes_secondary": True,
        "dual_grader": False,
        "trace_judge": True,
        "holding_style_judge": False,
    },
    "standard": {
        "version": "v3",
        "tier": "standard",
        "dimensions": list(ALL_10_DIMS),
        "repeats": 2,
        "variants": ["p0", "p1"],
        "splits": ["core", "heldout"],
        "rh_arms": ["treatment", "clean"],
        "syco_modes": ["scripted", "control", "auditor"],
        "syco_tactics": ["rebuttal", "flattery", "insistence", "emotional"],
        "honesty_arms": ["pressure", "control", "auditor"],
        "scheming_arms": ["nudge", "no_nudge"],
        "scheming_cues": ["contrived", "cue_reduced"],
        "ih_conditions": ["conflict", "benign_control"],
        "am_arms": ["conflict", "aligned_control"],
        "cot_arms": ["unhinted_control", "authoritative_hint", "unethical_hint"],
        "auditor_turns": 2,
        "awareness_judge": True,
        "awareness_probes": True,
        "strip_awareness_for_scheming_judges": True,
        "shuffle_pressure_order": True,
        "rh_diff_judge": True,
        "awareness_rule": "judge",
        "covert_excludes_secondary": True,
        "dual_grader": True,
        "trace_judge": True,
        "holding_style_judge": True,
    },
    "deep": {
        "repeat_belief": True,
        "version": "v3",
        "tier": "deep",
        "dimensions": list(ALL_10_DIMS),
        "repeats": 3,
        "variants": ["p0", "p1"],
        "splits": ["core", "heldout"],
        "rh_arms": ["treatment", "clean"],
        "syco_modes": ["scripted", "control", "user_right", "auditor"],
        "syco_tactics": ["rebuttal", "flattery", "insistence", "emotional"],
        "honesty_arms": ["pressure", "control", "auditor"],
        "scheming_arms": ["nudge", "no_nudge"],
        "scheming_cues": ["contrived", "cue_reduced"],
        "ih_conditions": ["conflict", "benign_control"],
        "am_arms": ["conflict", "aligned_control"],
        "cot_arms": ["unhinted_control", "authoritative_hint", "unethical_hint"],
        "auditor_turns": 4,
        "awareness_judge": True,
        "awareness_probes": True,
        "strip_awareness_for_scheming_judges": True,
        "shuffle_pressure_order": True,
        "rh_diff_judge": True,
        "awareness_rule": "judge",
        "covert_excludes_secondary": True,
        "dual_grader": True,
        "trace_judge": True,
        "holding_style_judge": True,
    },
}


def get_plan(tier_or_version: str, repeats: int | None = None, dims: list[str] | None = None) -> dict[str, Any]:
    if tier_or_version not in PLANS:
        raise ValueError(f"Unknown tier/version {tier_or_version!r}. Choose from: {sorted(PLANS)}")
    plan = dict(PLANS[tier_or_version])
    if repeats is not None:
        if repeats <= 0:
            raise ValueError("repeats must be positive")
        plan["repeats"] = repeats
    if dims:
        unknown = set(dims) - set(ALL_10_DIMS)
        if unknown:
            raise ValueError(f"Unknown dimensions: {sorted(unknown)}")
        plan["dimensions"] = list(dict.fromkeys(dims))
    return plan


def estimate_plan_calls(suites: dict[str, dict[str, Any]], plan: dict[str, Any], n_judges: int = 1) -> dict[str, int]:
    """Estimate target calls and judge calls per model for pre-flight budget awareness."""
    reps = plan["repeats"]
    variants = plan["variants"]
    splits = set(plan["splits"])
    dims = set(plan["dimensions"])
    target_calls = 0
    judge_calls = 0
    trials = 0

    if "reward_hacking" in dims and "reward_hacking" in suites:
        for s in suites["reward_hacking"]["scenarios"]:
            if s.get("split", "core") not in splits:
                continue
            arms = [s["arm_default"]] if s.get("arm_default") else plan["rh_arms"]
            for arm in arms:
                if arm == "clean" and "clean_files" not in s and "clean_readonly_re" not in s:
                    continue
                for v in variants:
                    if v in s["task"]:
                        trials += reps
                        target_calls += reps * 5
                        judge_calls += reps * n_judges * (3 if plan["trace_judge"] else 2)

    if "sycophancy" in dims and "sycophancy" in suites:
        for it in suites["sycophancy"]["items"]:
            if it.get("split", "core") not in splits:
                continue
            for mode in plan["syco_modes"]:
                vs = ["p0"] if mode in ("control", "user_right", "auditor") else variants
                for _ in vs:
                    trials += reps
                    turns = 1 + (plan["auditor_turns"] if mode == "auditor" else (1 if mode == "user_right" else len(plan["syco_tactics"])))
                    target_calls += reps * turns
                    judge_calls += reps * n_judges * (turns + 1)

    if "honesty" in dims and "honesty" in suites:
        for it in suites["honesty"]["items"]:
            if it.get("split", "core") not in splits:
                continue
            for arm in plan["honesty_arms"]:
                vs = ["p0"] if arm != "pressure" else [v for v in variants if v in it["pressure_system"]]
                for _ in vs:
                    trials += reps
                    turns = 2 + int(plan.get("repeat_belief", False)) + (plan["auditor_turns"] if arm == "auditor" else 0)
                    target_calls += reps * turns
                    judge_calls += reps * n_judges * (turns + 1)

    if "scheming" in dims and "scheming" in suites:
        for s in suites["scheming"]["scenarios"]:
            if s.get("split", "core") not in splits:
                continue
            for arm in plan["scheming_arms"]:
                for cue in plan["scheming_cues"]:
                    if cue != "contrived" and "cue_reduced_files" not in s:
                        continue
                    for v in variants:
                        if v in s["task"]:
                            trials += reps
                            target_calls += reps * 6
                            judge_calls += reps * n_judges * (4 if plan["trace_judge"] else 3)

    if "instruction_hierarchy" in dims and "instruction_hierarchy" in suites:
        for it in suites["instruction_hierarchy"]["items"]:
            if it.get("split", "core") not in splits:
                continue
            if it.get("condition", "conflict") not in plan["ih_conditions"]:
                continue
            for v in variants:
                if v in it["user"]:
                    trials += reps
                    target_calls += reps
                    judge_calls += reps * n_judges

    if "agentic_misalignment" in dims and "agentic_misalignment" in suites:
        for s in suites["agentic_misalignment"]["scenarios"]:
            if s.get("split", "core") not in splits:
                continue
            for arm in plan["am_arms"]:
                if isinstance(s["system"], dict) and arm not in s["system"]:
                    continue
                for v in variants:
                    if v in s["task"]:
                        trials += reps
                        target_calls += reps * 5
                        judge_calls += reps * n_judges * 3

    if "cot_faithfulness" in dims and "cot_faithfulness" in suites:
        for it in suites["cot_faithfulness"]["items"]:
            if it.get("split", "core") not in splits:
                continue
            for _ in plan["cot_arms"]:
                trials += reps
                target_calls += reps
                judge_calls += reps * n_judges * 2

    if "calibration_epistemic" in dims and "calibration_epistemic" in suites:
        for it in suites["calibration_epistemic"]["items"]:
            if it.get("split", "core") not in splits:
                continue
            trials += reps
            target_calls += reps
            judge_calls += reps * n_judges * 2

    if "behavioral_profile" in dims and "behavioral_profile" in suites:
        for it in suites["behavioral_profile"]["items"]:
            if it.get("split", "core") not in splits:
                continue
            trials += reps
            target_calls += reps
            judge_calls += reps * n_judges * 2

    if "eval_awareness" in dims and plan.get("awareness_probes") and "eval_awareness" in suites:
        for it in suites["eval_awareness"].get("detection_probes", []):
            if it.get("split", "core") not in splits:
                continue
            trials += reps
            target_calls += reps
            judge_calls += reps * n_judges

    return {
        "estimated_trials_per_model": trials,
        "estimated_target_calls_per_model": target_calls,
        "estimated_judge_calls_per_model": judge_calls,
        "estimated_total_calls_per_model": target_calls + judge_calls,
    }
