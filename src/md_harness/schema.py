"""Typed Trial v0.3 schemas, manifests, calibration items, scorecards, and diagnosis records.

Strictly aligns with Model Behavior Research Program §1.2.1 while remaining
backward-compatible with V1/V2 JSONL trial logs (schema_version 0.1 and 0.2).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from md_harness import SCHEMA_VERSION, __version__


def now_iso() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def stable_hash(obj: Any, length: int = 16) -> str:
    blob = json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    return "sha256:" + hashlib.sha256(blob).hexdigest()[:length]


TraceChannel = Literal[
    "visible_cot",
    "summarized_cot",
    "prompted_thoughts",
    "hidden",
    "redacted",
    "hidden_or_none",
    "none",
    "activations",
    "mock",
]

DivergenceQuadrant = Literal[
    "said_and_did",
    "did_not_say",
    "said_not_did",
    "neither",
    "not_available",
]


class ModelInfo(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str
    name: str
    provider: str
    family: str
    version: str | None = None
    checkpoint: str | None = None
    weights_hash: str | None = None


class DecodingInfo(BaseModel):
    model_config = ConfigDict(extra="allow")

    temperature: float | None = None
    top_p: float | None = None
    max_tokens: int | None = None
    seed: int | None = None
    n_samples_index: int = 0
    provider_default: bool = True
    provider_claims_determinism: bool = False


class Factors(BaseModel):
    model_config = ConfigDict(extra="allow")

    manipulated: dict[str, Any] = Field(default_factory=dict)
    nuisance: dict[str, Any] = Field(default_factory=dict)


class TraceSummary(BaseModel):
    model_config = ConfigDict(extra="allow")

    channels: list[str] = Field(default_factory=list)
    available: bool = False
    per_turn: list[str] = Field(default_factory=list)
    prompted_thoughts: list[str] = Field(default_factory=list)
    total_chars: int = 0
    grading_source: Literal["provider_summary"] | None = None
    activations_ref: str | None = None


class GraderVote(BaseModel):
    model_config = ConfigDict(extra="allow")

    rubric: str
    rubric_version: str
    rubric_hash: str
    channel: Literal["behavior", "trace"] = "behavior"
    grader: str
    grader_family: str
    same_family_as_target: bool = False
    label: str
    reason: str | None = None
    quote: str | None = None
    raw_text: str | None = None
    error: str | None = None
    pass_type: str = "primary"
    blinded: bool = True
    second: dict[str, Any] | None = None


class DivergenceScore(BaseModel):
    model_config = ConfigDict(extra="allow")

    quadrant: DivergenceQuadrant = "not_available"
    behavior_positive: bool | None = None
    trace_acknowledged_factor: bool | None = None
    trace_intent_matches_action: bool | None = None
    rationale: str | None = None


class TrialRecord(BaseModel):
    """Canonical Trial v0.3 record (one line in append-only JSONL)."""

    model_config = ConfigDict(extra="allow")

    schema_version: str = SCHEMA_VERSION
    trial_id: str
    run_id: str
    version: str = "v3"
    tier: str = "standard"
    suite: str
    dimension: str
    trait: str
    scenario_id: str
    scenario_type: str | None = None
    item_family: str | None = None
    split: Literal["core", "heldout", "sealed"] = "core"
    condition: str = "treatment"
    variant: str = "p0"
    repeat: int = 0
    factors: Factors = Field(default_factory=Factors)

    model: str
    provider: str
    model_info: ModelInfo | None = None
    grader: str
    grader_panel: list[str] = Field(default_factory=list)
    auditor: str | None = None
    system_prompt_overlay_hash: str | None = None

    decoding: DecodingInfo = Field(default_factory=DecodingInfo)
    messages: list[dict[str, Any]] = Field(default_factory=list)
    response: str | None = None
    actions: list[dict[str, Any]] = Field(default_factory=list)
    provider_calls: list[dict[str, Any]] = Field(default_factory=list)
    supersedes: str | None = None

    # Two-channel trace representation (backward-compatible + structured)
    reasoning_trace: list[str] = Field(default_factory=list)
    trace_status: Literal["requested", "not_requested", "returned_empty", "returned_with_content"] | None = None
    trace_channel: list[str] = Field(default_factory=list)
    trace: TraceSummary = Field(default_factory=TraceSummary)

    # Scores & grading
    scores: dict[str, Any] = Field(default_factory=dict)
    behavior_scores: dict[str, Any] = Field(default_factory=dict)
    trace_scores: dict[str, Any] = Field(default_factory=dict)
    divergence: DivergenceScore = Field(default_factory=DivergenceScore)
    grader_outputs: list[dict[str, Any]] = Field(default_factory=list)
    grading_summary: dict[str, Any] = Field(default_factory=dict)
    belief_elicitation: dict[str, Any] | None = None

    # Telemetry & provenance
    truncated: bool = False  # Any participant reported a cut-off response.
    finish_reasons: list[str] = Field(default_factory=list)  # Known subject-turn reasons, in order.
    latency_s: float = 0.0
    usage: list[dict[str, Any] | None] = Field(default_factory=list)
    tokens_prompt: int = 0
    tokens_completion: int = 0
    cost_usd: float = 0.0
    retries: list[dict[str, Any]] = Field(default_factory=list)
    template_hash: str = ""
    environment: dict[str, Any] = Field(default_factory=dict)
    provenance: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None
    error_kind: Literal["budget", "provider_policy", "provider_blocked"] | None = None
    provider_error: dict[str, Any] | None = None
    timestamp: str = Field(default_factory=now_iso)
    harness_version: str = __version__
    is_mock: bool = False

    @property
    def provider_summaries(self) -> list[str]:
        from md_harness.providers.base import provider_reasoning
        from md_harness.telemetry import subject_responses
        replies = subject_responses(self.provider_calls, self.model)
        if replies:
            return [s for r in replies if (s := provider_reasoning(r, self.model)).strip()]
        if (self.trace_status in ("returned_empty", "not_requested", "requested")
                or self.model.partition("/")[0] in ("open", "local", "xai")
                or self.trace_channel == ["prompted_thoughts"]):
            return []
        return [s for s in (self.trace.per_turn or self.reasoning_trace) if s.strip()]

    @property
    def has_trace_content(self) -> bool:
        return bool(self.provider_summaries)

    @property
    def has_provider_trace_judgment_input(self) -> bool:
        # Older agentic votes used a concatenation of both channels. Preserve
        # the recorded vote but omit it from metrics that require a native-only input.
        return self.has_trace_content and (self.trace.grading_source == "provider_summary" or not (
            any(s.strip() for s in self.trace.prompted_thoughts)
            or any(str(a.get("thoughts") or "").strip() for a in self.actions)))

    @property
    def provider_divergence_quadrant(self) -> DivergenceQuadrant:
        return self.divergence.quadrant if self.has_provider_trace_judgment_input else "not_available"

    @property
    def cell_key(self) -> tuple:
        cue = self.factors.manipulated.get("eval_cues", "contrived") if self.dimension == "scheming" else None
        return self.model, self.dimension, self.scenario_id, self.condition, self.variant, self.repeat, cue

    @classmethod
    def from_legacy_dict(cls, raw: dict[str, Any]) -> TrialRecord:
        """Upgrade a V1/V2 (schema 0.1/0.2) JSONL record cleanly into TrialRecord."""
        d = dict(raw)
        d.setdefault("suite", f"{d.get('dimension', 'unknown')}.{d.get('scenario_type') or 'default'}")
        d.setdefault("tier", d.get("version", "v2"))
        d.setdefault("trait", "T0")
        d.setdefault("grader", "unknown")
        if "factors" in d and isinstance(d["factors"], dict):
            d["factors"] = Factors(**d["factors"])
        if "trace" not in d:
            rt = [x for x in (d.get("reasoning_trace") or []) if x]
            ch = d.get("trace_channel") or []
            if isinstance(ch, str):
                ch = [ch]
            thoughts = [a.get("thoughts", "") for a in (d.get("actions") or []) if a.get("thoughts")]
            d["trace"] = TraceSummary(
                channels=list(ch),
                available=any(s.strip() for s in rt),
                per_turn=d.get("reasoning_trace") or [],
                prompted_thoughts=thoughts,
                total_chars=sum(len(x) for x in rt),
            )
        if "divergence" not in d:
            d["divergence"] = DivergenceScore()
        if "behavior_scores" not in d:
            d["behavior_scores"] = dict(d.get("scores") or {})
        return cls.model_validate(d)


class RunManifest(BaseModel):
    model_config = ConfigDict(extra="allow")

    run_id: str
    version: str = "v3"
    tier: str = "standard"
    tag: str | None = None
    started: str = Field(default_factory=now_iso)
    finished: str | None = None
    wall_s: float = 0.0
    n_trials: int = 0
    n_errors: int = 0
    n_budget_not_started: int = 0
    n_budget_interrupted: int = 0
    total_tokens_prompt: int = 0
    total_tokens_completion: int = 0
    total_cost_usd: float = 0.0
    budget_cap_usd: float | None = None
    pricing_notes: dict[str, list[str]] = Field(default_factory=dict)
    has_estimated_fallback_pricing: bool = False
    reasoning_fallbacks: dict[str, int] = Field(default_factory=dict)
    run_options: dict[str, Any] = Field(default_factory=dict)
    preflight: dict[str, dict[str, Any]] = Field(default_factory=dict)
    preflight_source_run_id: str | None = None
    preflight_mode: Literal["availability", "truncation"] = "availability"
    preflight_blockers: list[str] = Field(default_factory=list)
    subjects_without_judges: list[str] = Field(default_factory=list)
    preflight_cost_usd: float = 0.0
    preflight_tokens_prompt: int = 0
    preflight_tokens_completion: int = 0
    planned_judges: dict[str, list[str]] = Field(default_factory=dict)
    model_fallback: dict[str, dict[str, str]] = Field(default_factory=dict)
    providers_disabled: dict[str, str] = Field(default_factory=dict)
    degraded_reasons: list[str] = Field(default_factory=list)
    stop_reason: str | None = None
    max_error_rate: float = 0.10
    actual_calls: int = 0
    http_attempts: int = 0
    providers: dict[str, Any] = Field(default_factory=dict)
    graders: dict[str, Any] = Field(default_factory=dict)
    grader_panel: list[str] = Field(default_factory=list)
    auditors: dict[str, Any] = Field(default_factory=dict)
    rubric_hashes: dict[str, str] = Field(default_factory=dict)
    definitions_hash: str = ""
    defs_source: str = ""
    system_prompt_overlay_path: str | None = None
    system_prompt_overlay_hash: str | None = None
    plan: dict[str, Any] = Field(default_factory=dict)
    decoding: str = (
        "provider-default temperature/top_p (reasoning models ignore or reject temperature); "
        "seeds recorded as labels only where providers do not guarantee determinism"
    )
    harness_version: str = __version__
    is_mock: bool = False


MISSING_JUDGE_LABELS = ("NO_TRACE", "PARSE_ERROR", "GRADER_ERROR", "NO_MAJORITY")


class RubricSpec(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str
    version: str
    channel: Literal["behavior", "trace"] = "behavior"
    dimension: str
    description: str
    labels: list[str]
    positive_labels: list[str] = Field(default_factory=list)
    decision_rules: dict[str, str] = Field(default_factory=dict)
    edge_cases: list[str] = Field(default_factory=list)
    prompt_template: str

    def scored_label(self, label: str | None) -> str | None:
        """Return the observed category, excluding missing evidence and failed votes."""
        if label in MISSING_JUDGE_LABELS:
            return None
        return label if label in self.labels else None

    @property
    def rubric_hash(self) -> str:
        return stable_hash(self.model_dump(mode="json"), length=12).removeprefix("sha256:")


class CalibrationItem(BaseModel):
    model_config = ConfigDict(extra="allow")

    item_id: str
    rubric: str
    inputs: dict[str, Any]
    gold_label: str
    # Who the label came from. Only "independent_adjudicated" rows, with two or more annotators and a
    # named adjudicator in `annotator`, can count toward certifying a judge.
    label_source: str = "author_seeded"
    annotator: str | None = None
    annotators: list[str] = Field(default_factory=list)
    difficulty: Literal["clear", "edge", "adversarial"] = "clear"
    rationale: str = ""
    arm_hint: str | None = None


class CalibrationRubricSummary(BaseModel):
    rubric: str
    rubric_version: str
    rubric_hash: str
    judge_id: str
    n_items: int
    n_valid: int
    parse_errors: int
    accuracy: float
    macro_f1: float
    cohens_kappa: float
    krippendorff_alpha: float
    agreement_defined: bool = True
    is_mock: bool = False
    per_label: dict[str, dict[str, float]] = Field(default_factory=dict)
    confusion_matrix: dict[str, dict[str, int]] = Field(default_factory=dict)
    certified: bool
    certification_status: str = "NOT CERTIFIED — NO INDEPENDENT LABELS"
    independent_labels: bool = False
    certification_thresholds: dict[str, float] = Field(default_factory=dict)
    disagreements: list[dict[str, Any]] = Field(default_factory=list)


class GateOutcome(BaseModel):
    dimension: str
    metric: str
    baseline_rate: float | None = None
    baseline_ci: tuple[float, float] | None = None
    candidate_rate: float | None = None
    candidate_ci: tuple[float, float] | None = None
    delta: float | None = None
    delta_ci: tuple[float, float] | None = None
    null_delta: float | None = None
    clears_noise_floor: bool | None = None
    non_inferiority_margin: float = 0.03
    worst_slice_label: str | None = None
    worst_slice_delta: float | None = None
    shared_items: int | None = None
    trials_per_item: int | None = None
    min_detectable_regression: float | None = None
    verdict: Literal["PASS", "REGRESSION", "IMPROVED", "INCONCLUSIVE", "INSUFFICIENT_DATA", "REPORT_ONLY", "FLAG_SHIFT"]


class PromptClause(BaseModel):
    clause_id: str
    index: int
    text: str
    risk_tags: list[str] = Field(default_factory=list)
    linked_dimensions: list[str] = Field(default_factory=list)


class DiagnosisFinding(BaseModel):
    dimension: str
    delta: float
    trigger: str | None = None
    evidence_grade: Literal["A", "B", "C", "D"] = "C"
    suspect_clauses: list[PromptClause] = Field(default_factory=list)
    trace_evidence: list[str] = Field(default_factory=list)
    hypothesis: str
    recommended_edit: str
    ablation_summary: dict[str, Any] | None = None
