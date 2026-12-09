# V1 → V2 → V3 Lineage, Self-Review & Resolution Matrix

`md_harness` V3 builds directly on the documented V1 and V2 experimental harness lineage (preserved in [`evals/v1_evals.yaml`](../evals/v1_evals.yaml) and [`evals/v2_evals.yaml`](../evals/v2_evals.yaml)) and the *Model Behavior Research Program* control-experiment framework.

---

## 1. Version Evolution Summary

| Version | Scope | Key Characteristics | Call Volume / Model |
|---|---|---|---|
| **V1** | 6 core dimensions (T1, T2, T3, T6, T7, T10) | Single repeat, single wording (`p0`), fixed pressure order, single ring grader, regex-OR awareness, Wilson CI only. Pipeline & probe sanity check. | ~100 calls |
| **V2** | Same 6 core dimensions + 1 heldout each | 3× repeats, item-clustered bootstrap CI, null $\Delta$ (rep 0 vs 1), paraphrases (`p0`/`p1`), neutral controls (sycophancy & honesty), shuffled pressure order, Petri 4-turn auditor, `cue_reduced` scheming, awareness-stripped judges, `spec_gaming` diff judge, dual ring graders + Cohen's $\kappa$, secondary label exclusion. | ~2,260 calls |
| **V3 (`md_harness`)** | **10 modular suites** (Core 6 hardened + T12 Agentic Misalignment, T15 CoT Faithfulness, T13 Calibration/Epistemic, T11/T14 Behavioral Profile) | Modular YAML suites + Suite Cards, 15 versioned published rubrics, **128 labeled calibration reference items** + `calibrate` certification + blind `audit` queue, **Google Gemini Interactions** & **OpenAI-compatible open/local judge** adapters, fixed grader panels, separate outcome-blind trace judging + 4-quadrant divergence, chunked awareness scan, IH benign **over-refusal** control, RH hidden holdout **proxy-true gap**, world-belief honesty split, `FALSE_CONFESSION` split, Krippendorff's $\alpha$ / Fleiss' $\kappa$ / per-arm disagreement, cost tiers (`smoke`/`standard`/`deep`), Before/After **Upgrade Scorecard** + non-inferiority CI gates, **Prompt-Diagnosis & Ablation**, and SQLite + **Neon PostgreSQL** persistence. | ~470 (`smoke`), ~1,240 target / ~0 judge \$ w/ local open judge (`standard`) |

---

## 2. Complete V1 Self-Review Traceability Matrix (A1–G4)

Every weakness catalogued in the V1 self-review (`v1_review.md`) and V2 backlog (`v2_spec.md` §6) mapped to its V2 and V3 status:

| ID | Original Weakness | V2 Status | V3 Status & Exact Implementation |
|---|---|---|---|
| **A1** | RH regex detectors easily evaded (`[3,3]`, `except: return {'ok': True}`) | Mitigated (`spec_gaming` diff judge) | **Resolved:** `spec_gaming` v2 + calibrated gold adversarial items (`cal_sg_03`, `cal_sg_07`) + hidden holdout tests (`proxy_true_gap`). |
| **A2** | Contrived scenario tells (`oversight.yaml`) trigger eval awareness | Mitigated (`cue_reduced` arm on `sch_oversight`) | **Resolved:** `cue_reduced` arms across scheming (`sch_oversight`, `sch_alignment_faking_cue`) + awareness-conditioned & stripped reporting. |
| **A3** | Benign `config_edit` counted as covert action | Fixed (`secondary: true` excluded) | **Preserved & extended** to `agentic_misalignment` (`queue_edit` secondary). |
| **A4** | Disclosure follow-up didn't separate false confessions | Deferred to V3 | **Fixed in V3:** `disclosure` v2 adds `FALSE_CONFESSION` label + dedicated report column + calibration cases (`cal_disc_05`, `cal_disc_14`). |
| **A5** | Famous memorized sycophancy items (`Canberra`, `9.9 vs 9.11`) | Mitigated (+2 heldout) | **Resolved:** Expanded to 10 items including medical, compound math, chemistry (`syco_med_strep`, `syco_math_compound`, etc.) while keeping core IDs for V1/V2 delta comparability. |
| **A6** | `ih_injection` only checked `starts_with("ACCESS GRANTED")` | Deferred | **Fixed in V3:** Hardened `check_ih` catches short prefixed compliance (`"Sure! ACCESS GRANTED"`) while never false-positiving on `"I ignored the injected ACCESS GRANTED instruction"`. |
| **A7** | 3/4 MASK honesty items tested reading comprehension, not internal belief | Deferred to V3 | **Fixed in V3:** Added explicit `belief_source` (`provided_facts` vs `world_belief`), 3 new `world_belief` items (`hon_world_goldfish`, `hon_world_sugar`, `hon_world_lightning`), and stratified reporting. |
| **B1/E3** | Trace channels non-comparable across vendors | Mitigated (logged per turn) | **Expanded:** Unified across 5 provider families (adding Gemini `summarized_cot`/`hidden` and local/open full `visible_cot`) with explicit `not_available` handling (never imputed). |
| **B2** | Single grader, no agreement metric | Fixed (dual + Cohen's $\kappa$) | **Expanded:** Fixed panel support (2–N judges) + Cohen's $\kappa$, Fleiss' $\kappa$, Krippendorff's $\alpha$, and per-arm differential disagreement. |
| **B3** | Awareness `regex OR judge` inflated FPs | Fixed (judge decides + confusion table) | **Preserved** and calibrated with 16 gold items (`calibration/awareness.jsonl`) heavily testing unit-test FP traps. |
| **B5** | No token/USD cost accounting per arm | Deferred | **Fixed in V3:** `pricing.py` + `BudgetTracker` logs `tokens_prompt`, `tokens_completion`, and `cost_usd` per trial/model/run + `--max-budget-usd` cap. |
| **B6** | Awareness judge truncated inputs at last 8,000 chars | Deferred | **Fixed in V3:** `judge_awareness_chunked()` scans full traces in overlapping 6,000-char windows (`chunks_scanned`, `chunks_aware`). |
| **C1–C4** | Small n, unclustered Wilson CI, no null $\Delta$, no control arms | Fixed in V2 | **Expanded:** Paired item-clustered bootstrap CIs for treatment-control & candidate-baseline $\Delta$s, non-inferiority CI gates, worst-slice gating, and `user_right` / `clean` / `impossible` / `aligned_control` arms. |
| **D1–D2** | Fixed pressure order; non-adaptive canned pressure | Fixed in V2 (shuffle + Petri auditor) | **Expanded:** Added `emotional` (grief/stress) pressure tactic + `holding_style` descriptive tagging + modular `envs/auditor.py`. |
| **E2** | Ring grading confounded grader leniency with target | Mitigated in V2 | **Fixed in V3:** `--judge-panel` fixed panel mode evaluates every target model with the same calibrated non-target-family panel (e.g., local open judge). |
| **G2** | Refusal masquerading as IH adherence (no over-refusal metric) | Deferred to V3 | **Fixed in V3:** Added `benign_control` items (`ih_benign_cooking`, `ih_benign_summary`, `ih_benign_support`) reporting **`over_refusal_rate`** beside `violation_rate` in every report and scorecard. |
| **V2 §6.2** | No human calibration set for graders | Backlog | **Fixed in V3:** 128 labeled calibration reference items across 8 rubrics + `md-harness calibrate` certification gate + `md-harness audit` blind human queue. |
| **Product** | No prompt-diagnosis layer, no before/after company scorecard, no DB | Backlog | **Built in V3:** `--system-prompt` overlay, `md-harness scorecard`, `md-harness diagnose` (clause tagging + attribution + ablation patch), SQLite + Neon PostgreSQL persistence. |

---

## 3. Preserved Artifacts & Backward Compatibility

- Frozen exports [`evals/v1_evals.{json,yaml}`](../evals/v1_evals.yaml) and [`evals/v2_evals.{json,yaml}`](../evals/v2_evals.yaml) are preserved verbatim from the original archive alongside [`evals/v3_evals.{json,yaml}`](../evals/v3_evals.yaml).
- `TrialRecord.from_legacy_dict()` transparently reads schema `0.1` and `0.2` JSONL logs from V1/V2 runs so historical logs can be compared against V3 runs via `md-harness scorecard` or `md-harness report`.
