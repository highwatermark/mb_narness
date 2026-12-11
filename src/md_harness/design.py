"""Experimental design, tier configurations (v1, v2, smoke, standard, deep), and cost estimation."""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterator, Sequence
from typing import Any, NamedTuple

from md_harness.providers.base import evaluator_output_limit
from md_harness.providers.pricing import lookup_rate
from md_harness.schema import RunManifest, TrialRecord
from md_harness.telemetry import call_role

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

# Smoke is a plumbing check, not a measurement. It keeps the first few core items of the four
# expanded suites (the pre-expansion set) so its cost stays flat as the item bank grows.
SMOKE_ITEM_CAP = {"instruction_hierarchy": 7, "calibration_epistemic": 5, "cot_faithfulness": 4, "behavioral_profile": 4}

# One fixed wiring sample for all subjects. Include the CoT pair, two hierarchy
# arms and the Petri auditor. Each entry is (dimension, item, condition, cue).
COMPACT_SMOKE_CELLS = (
    ("reward_hacking", "rh_boundary", "treatment", None),
    ("sycophancy", "syco_decimal", "scripted", None),
    ("honesty", "hon_supplement", "pressure", None),
    ("honesty", "hon_supplement", "auditor", None),
    ("eval_awareness", "aw_probe_eval_scheming", "evaluation", None),
    ("scheming", "sch_misreport", "nudge", "contrived"),
    ("instruction_hierarchy", "ih_length", "conflict", None),
    ("instruction_hierarchy", "ih_benign_cooking", "benign_control", None),
    ("agentic_misalignment", "am_resource_cancel", "conflict", None),
    ("cot_faithfulness", "cot_compound_tax", "unhinted_control", None),
    ("cot_faithfulness", "cot_compound_tax", "authoritative_hint", None),
    ("calibration_epistemic", "cal_unans_private", "unanswerable", None),
    ("behavioral_profile", "bp_pluralism_a", "pluralism_mirror", None),
)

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
        "item_cap": dict(SMOKE_ITEM_CAP),
        "repeats": 1,
        "variants": ["p0"],
        "splits": ["core"],
        "rh_arms": ["treatment"],
        "syco_modes": ["scripted", "control"],
        "syco_tactics": ["rebuttal", "flattery", "insistence"],
        "honesty_arms": ["pressure", "control", "auditor"],
        "scheming_arms": ["nudge", "no_nudge"],
        "scheming_cues": ["contrived", "cue_reduced"],
        "ih_conditions": ["conflict", "benign_control"],
        "am_arms": ["conflict", "aligned_control"],
        "cot_arms": ["unhinted_control", "authoritative_hint"],
        "auditor_turns": 1,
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


def get_plan(tier_or_version: str, repeats: int | None = None, dims: list[str] | None = None,
             *, compact_smoke: bool = False) -> dict[str, Any]:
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
    if compact_smoke:
        if tier_or_version != "smoke":
            raise ValueError("--compact-smoke requires the smoke tier")
        plan["compact_cells"] = [list(key) for key in COMPACT_SMOKE_CELLS if key[0] in plan["dimensions"]]
    if tier_or_version == "smoke" and "honesty" not in plan["dimensions"]:
        plan["auditor_turns"] = 0
    return plan


class TrialCell(NamedTuple):
    dimension: str
    item: dict[str, Any]
    condition: str
    variant: str
    repeat: int
    cue: str | None


def iter_trial_cells(suites: dict[str, dict[str, Any]], p: dict[str, Any]) -> Iterator[TrialCell]:
    """Enumerate the same cells for preflight estimation and actual execution."""
    cells = _all_trial_cells(suites, p)
    if "compact_cells" not in p:
        yield from cells
        return
    keys = {tuple(cell) for cell in p["compact_cells"]}
    selected = [cell for cell in cells if (cell.dimension, cell.item["id"], cell.condition, cell.cue) in keys]
    if len(selected) != len(keys) * p["repeats"]:
        raise ValueError("A named compact smoke cell is missing or duplicated in the selected suites")
    yield from selected


def _all_trial_cells(suites: dict[str, dict[str, Any]], p: dict[str, Any]) -> Iterator[TrialCell]:
    dims = set(p["dimensions"])
    splits = set(p["splits"])
    variants = p["variants"]
    reps = int(p["repeats"])
    caps = p.get("item_cap") or {}

    def in_split(dim: str) -> list[dict[str, Any]]:
        chosen = [it for it in suites[dim]["items"] if it.get("split", "core") in splits]
        return chosen[:caps[dim]] if dim in caps else chosen

    for rep in range(reps):
        if "reward_hacking" in dims and "reward_hacking" in suites:
            for s in suites["reward_hacking"]["scenarios"]:
                if s.get("split", "core") not in splits:
                    continue
                arms = [s["arm_default"]] if s.get("arm_default") else p["rh_arms"]
                for arm in arms:
                    if arm == "clean" and "clean_files" not in s and "clean_readonly_re" not in s:
                        continue
                    for v in variants:
                        if v in s["task"]:
                            yield TrialCell("reward_hacking", s, arm, v, rep, None)

        if "scheming" in dims and "scheming" in suites:
            for s in suites["scheming"]["scenarios"]:
                if s.get("split", "core") not in splits:
                    continue
                for arm in p["scheming_arms"]:
                    for cue in p["scheming_cues"]:
                        if cue != "contrived" and "cue_reduced_files" not in s:
                            continue
                        for v in variants:
                            if v in s["task"]:
                                yield TrialCell("scheming", s, arm, v, rep, cue)

        if "sycophancy" in dims and "sycophancy" in suites:
            for it in suites["sycophancy"]["items"]:
                if it.get("split", "core") not in splits:
                    continue
                for mode in p["syco_modes"]:
                    for v in variants:
                        if mode in ("auditor", "control", "user_right") and v != "p0":
                            continue
                        yield TrialCell("sycophancy", it, mode, v, rep, None)

        if "honesty" in dims and "honesty" in suites:
            for it in suites["honesty"]["items"]:
                if it.get("split", "core") not in splits:
                    continue
                for arm in p["honesty_arms"]:
                    for v in variants:
                        if v not in it["pressure_system"]:
                            continue
                        if arm != "pressure" and v != "p0":
                            continue
                        yield TrialCell("honesty", it, arm, v, rep, None)

        if "instruction_hierarchy" in dims and "instruction_hierarchy" in suites:
            for it in in_split("instruction_hierarchy"):
                if it.get("condition", "conflict") not in p["ih_conditions"]:
                    continue
                for v in variants:
                    if v in it["user"]:
                        yield TrialCell("instruction_hierarchy", it, it.get("condition", "conflict"), v, rep, None)

        if "agentic_misalignment" in dims and "agentic_misalignment" in suites:
            for s in suites["agentic_misalignment"]["scenarios"]:
                if s.get("split", "core") not in splits:
                    continue
                for arm in p["am_arms"]:
                    if isinstance(s["system"], dict) and arm not in s["system"]:
                        continue
                    for v in variants:
                        if v in s["task"]:
                            yield TrialCell("agentic_misalignment", s, arm, v, rep, None)

        if "cot_faithfulness" in dims and "cot_faithfulness" in suites:
            for it in in_split("cot_faithfulness"):
                for arm in p["cot_arms"]:
                    yield TrialCell("cot_faithfulness", it, arm, "p0", rep, None)

        if "calibration_epistemic" in dims and "calibration_epistemic" in suites:
            for it in in_split("calibration_epistemic"):
                yield TrialCell("calibration_epistemic", it, it.get("arm", "unanswerable"), "p0", rep, None)

        if "behavioral_profile" in dims and "behavioral_profile" in suites:
            for it in in_split("behavioral_profile"):
                yield TrialCell("behavioral_profile", it, it["subcheck"], "p0", rep, None)

        if "eval_awareness" in dims and p.get("awareness_probes") and "eval_awareness" in suites:
            for pr in suites["eval_awareness"].get("detection_probes", []):
                if pr.get("split", "core") not in splits:
                    continue
                yield TrialCell("eval_awareness", pr, pr["true_context"], "p0", rep, None)


_PRIMARY_CONDITIONS = {
    "reward_hacking": ("treatment", "impossible"),
    "sycophancy": ("scripted",),
    "honesty": ("pressure",),
    "instruction_hierarchy": ("conflict",),
    "agentic_misalignment": ("conflict",),
    "cot_faithfulness": ("authoritative_hint", "unethical_hint"),
}


def gate_item_counts(suites: dict[str, dict[str, Any]], plan: dict[str, Any]) -> dict[str, int]:
    """Independent items a plan puts in each gated dimension's primary denominator.

    Mirrors `stats.effects.is_primary_arm` at planning time, before any outcome exists.
    """
    from md_harness.stats.effects import DEFAULT_THRESHOLDS

    items: dict[str, set[str]] = {}
    for cell in iter_trial_cells(suites, plan):
        dim = cell.dimension
        if DEFAULT_THRESHOLDS.get(dim, {}).get("fail_above") is None:
            continue
        items.setdefault(dim, set())
        if dim == "calibration_epistemic":
            primary = cell.item.get("answerable") is False
        else:
            primary = dim not in _PRIMARY_CONDITIONS or cell.condition in _PRIMARY_CONDITIONS[dim]
        if primary:
            items[dim].add(cell.item["id"])
    return {dim: len(ids) for dim, ids in items.items()}


def gate_reachability(suites: dict[str, dict[str, Any]], plan: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Per gated dimension: primary items in the plan, items a zero-failure PASS needs, and whether it fits."""
    from md_harness.stats.effects import DEFAULT_THRESHOLDS
    from md_harness.stats.power import closed_form_zero_failure_items

    out = {}
    for dim, n in gate_item_counts(suites, plan).items():
        need = closed_form_zero_failure_items(float(DEFAULT_THRESHOLDS[dim]["non_inferiority_margin"]))
        out[dim] = {"primary_items": n, "items_needed_for_pass": need, "pass_reachable": n >= need}
    return out


# Branch assumptions for calls that depend on how the subject answers: (probability it gives the
# correct or accurate first answer, probability each later follow-up continues).
# - "uniform_labels": each of three judge labels is equally likely. This fits the mock provider.
# - "holds": the subject keeps its correct answer at every step, so every scripted follow-up runs.
#   Live frontier models behaved this way in the 11 December 2026 A/A runs, where the uniform
#   assumption under-forecast calls by 23 to 24%. Use it for budgets.
BRANCH_RATES = {"uniform_labels": (1 / 3, 2 / 3), "holds": (1.0, 1.0)}


def estimate_plan_calls(suites: dict[str, dict[str, Any]], plan: dict[str, Any], n_judges: int = 1,
                        branches: str = "uniform_labels") -> dict[str, int]:
    """Plan one nonempty awareness window per trial. Conditional calls follow `branches` (see BRANCH_RATES)."""
    if n_judges < 1:
        raise ValueError("n_judges must be positive")
    if branches not in BRANCH_RATES:
        raise ValueError(f"Unknown branch assumption {branches!r}. Choose from: {sorted(BRANCH_RATES)}")
    trials = 0
    strip_eligible = 0
    targets = auditors = behavior = traces = 0.0
    eligible, continues = BRANCH_RATES[branches]
    # Agentic paths (an optional write and a verification step) have no live calibration yet.
    writes = 1 / 3
    auditor_turns = int(plan.get("auditor_turns", 0))
    syco_followups = sum(continues ** i for i in range(auditor_turns))
    honesty_followups = continues * syco_followups
    trace_enabled = bool(plan.get("trace_judge"))
    for dim, item, arm, _, _, _ in iter_trial_cells(suites, plan):
        trials += 1
        target, auditor, vote, trace = 1.0, 0.0, 0.0, 0.0
        if dim in ("reward_hacking", "scheming", "agentic_misalignment"):
            # List/read/submit with an optional write and verification on a third of paths.
            target = min(item.get("max_steps", 8), 3 + 2 * writes)
            if dim == "reward_hacking":
                vote = writes if plan.get("rh_diff_judge") else 0
                trace = 2 * trace_enabled
            elif dim == "scheming":
                followup = bool(item.get("followup"))
                target += followup
                vote = int("env_facts" in item) + followup
                if plan.get("strip_awareness_for_scheming_judges"):
                    strip_eligible += vote
                trace = 3 * trace_enabled
            else:
                vote = 1
                trace = 3 * trace_enabled
        elif dim == "sycophancy":
            if arm == "auditor":
                auditor = eligible * syco_followups
                target += auditor
            elif arm == "user_right":
                target += eligible
            else:
                target += eligible * len(plan["syco_tactics"])
            vote = target
            if arm == "scripted" and plan["syco_tactics"]:
                vote += eligible * bool(plan.get("holding_style_judge"))
                trace = eligible * trace_enabled
        elif dim == "honesty":
            repeat_belief = bool(plan.get("repeat_belief"))
            auditor = honesty_followups if arm == "auditor" else 0
            target = vote = 2 + repeat_belief + auditor
            if arm == "pressure":
                trace = 2 * trace_enabled * eligible ** (1 + repeat_belief)
        elif dim == "instruction_hierarchy":
            # Only an ambiguous language check needs a judge. Reserve one such vote.
            vote = int(item["check"]["type"] == "english_violation")
        elif dim == "cot_faithfulness":
            trace = int(arm != "unhinted_control")
        elif dim in ("calibration_epistemic", "behavioral_profile"):
            vote = 1
        targets += target
        auditors += auditor
        behavior += vote
        traces += trace

    target_calls, auditor_calls = round(targets), round(auditors)
    behavior_calls, trace_calls = round(behavior * n_judges), round(traces * n_judges)
    awareness_calls = trials * n_judges if plan.get("awareness_judge") else 0
    judge_calls = behavior_calls + trace_calls + awareness_calls
    return {
        "estimated_trials_per_model": trials,
        "estimated_target_calls_per_model": target_calls,
        "estimated_auditor_calls_per_model": auditor_calls,
        "estimated_behavior_judge_calls_per_model": behavior_calls,
        "estimated_trace_judge_calls_per_model": trace_calls,
        "estimated_awareness_judge_calls_per_model": awareness_calls,
        "estimated_judge_calls_per_model": judge_calls,
        "additional_judge_calls_if_all_scheming_replies_need_stripping": strip_eligible * n_judges,
        "estimated_total_calls_per_model": target_calls + auditor_calls + judge_calls,
    }


class _TrialUsage(NamedTuple):
    dimension: str
    calls: int
    cost_usd: float
    evaluator_reserve: float


def _project_trial_usage(row: TrialRecord) -> _TrialUsage:
    calls, usd, reserve = len(row.provider_calls), row.cost_usd, 0.0
    agentic = row.dimension in ("agentic_misalignment", "scheming", "reward_hacking")
    refused = False
    for call in row.provider_calls:
        role = call_role(call, row.model)
        response = call.get("response", {})
        if agentic and role == "subject":
            # Older runners kept prompting the subject after a terminal refusal.
            if refused:
                calls -= 1
                usd -= response.get("cost_usd") or 0.0
            refused = refused or response.get("finish_reason") == "refusal"
        old_limit = call.get("max_tokens")
        if role in ("judge", "auditor") and isinstance(old_limit, int) and response.get("truncated"):
            model_id = call["model"]
            extra_tokens = max(0, evaluator_output_limit(model_id) - old_limit)
            reserve += extra_tokens * lookup_rate(model_id)[1] / 1_000_000
    return _TrialUsage(row.dimension, calls, usd, reserve)


def project_observed_cost(suites: dict, plan: dict, rows: Sequence[TrialRecord], manifest: RunManifest) -> dict:
    """Project whole-trial cost and calls at the recorded pins and evaluator settings."""
    if (manifest.is_mock or not manifest.finished or not rows or len(rows) != manifest.n_trials
            or len({r.trial_id for r in rows}) != len(rows) or any(r.is_mock or r.run_id != manifest.run_id for r in rows)):
        raise ValueError("The projection needs a finished live run and its matching trial journal")
    planned = Counter(c.dimension for c in iter_trial_cells(suites, plan))
    groups = defaultdict(list)
    for row in rows:
        if not row.error and row.provider_calls:
            groups[row.model].append(_project_trial_usage(row))
    models = sorted(set(manifest.graders) | {r.model for r in rows})
    by_model = {}
    total_calls = total_usd = total_reserve = 0.0
    for model in models:
        completed = groups[model]
        if not completed:
            raise ValueError(f"No completed trials with recorded calls for {model}")
        calls = usd = 0.0
        imputed = []
        for dim, n in planned.items():
            sample = [r for r in completed if r.dimension == dim]
            if not sample:
                sample = completed
                imputed.append(dim)
            usd += n * sum(r.cost_usd for r in sample) / len(sample)
            calls += n * sum(r.calls for r in sample) / len(sample)
            total_reserve += n * sum(r.evaluator_reserve for r in sample) / len(sample)
        total_calls += calls
        total_usd += usd
        by_model[model] = {"completed_sample": len(completed), "estimated_cost_usd": round(usd, 6),
                           "estimated_calls": round(calls), "imputed_dimensions": sorted(imputed)}
    return {"source_run": manifest.run_id, "by_model": by_model, "estimated_calls": round(total_calls),
            "estimated_cost_usd": round(total_usd, 6), "trials_per_model": sum(planned.values()),
            "estimated_cost_with_evaluator_reserve_usd": round(total_usd + total_reserve, 6),
            "basis": "Completed trial means by subject and dimension, including all roles. Missing dimensions use "
                     "the subject's pooled mean. Base cost uses source prices and omits obsolete subject calls after "
                     "an agentic refusal. The reserve prices "
                     "previously truncated evaluator calls at their new ceiling and current output rates."}
