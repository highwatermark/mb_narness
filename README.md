# `md_harness` (V3) — Model Behavior Evaluation & Regression Harness

A research-grade and engineering-ready **control-experiment evaluation harness** for measuring, auditing, and managing LLM behavioral traits across model releases and system-prompt changes.

Built to unify three layers in one modular Python package:
1. **Control-Experiment Research Core:** Measures causal treatment-minus-control deltas ($\Delta$), item-clustered bootstrap CIs, null $\Delta$ noise floors, two-channel behavior-vs-trace divergence, and eval-awareness controls across **10 behavioral suites** (T1–T15).
2. **Blind judging and calibration.** Programmatic detectors and fixed or rotating judge panels score model behavior. The package includes 128 labeled reference items across eight rubrics and reports agreement and per-arm disagreement. The supplied rows have no annotator records.
3. **Company Upgrade Scorecard & Prompt Diagnosis:** Drop in your own production system prompt (`--system-prompt`), run your current model vs. a candidate release, get a non-inferiority CI **Ship / Hold / Investigate Scorecard**, and trace regressions back to specific prompt clauses with proposed edits for a controlled follow-up run.

---

## Published Documentation Suite

| Document | Contents |
|---|---|
| [`docs/RUBRICS.md`](docs/RUBRICS.md) | All 15 published behavior & trace rubrics, versions, SHA-256 hashes, label definitions, and edge-case rules |
| [`docs/REASONING_AND_TRACES.md`](docs/REASONING_AND_TRACES.md) | Trace channels across 5 providers, two-channel rule, outcome-blind trace grading, and 4-quadrant divergence |
| [`docs/LOGGING_AND_SCHEMA.md`](docs/LOGGING_AND_SCHEMA.md) | Trial v0.3 JSONL spec, RunManifest spec, SQLite & Neon PostgreSQL DDL, ReplayProvider, and mock quarantine |
| [`docs/JUDGING_AND_CALIBRATION.md`](docs/JUDGING_AND_CALIBRATION.md) | Anti-self-preference judging, fixed panel & open-model judges, $\alpha$/$\kappa$, certification gate, and blind human audit |
| [`docs/SCORECARD_AND_PROMPT_DIAGNOSIS.md`](docs/SCORECARD_AND_PROMPT_DIAGNOSIS.md) | Before-vs-after upgrade scorecard, non-inferiority CI gates, Trait Genome, prompt-clause attribution & ablation |
| [`docs/HOW_TO.md`](docs/HOW_TO.md) | Complete operator runbook: setup, local Ollama/vLLM judges, budget tiers, custom prompts, Neon DB, extending suites |
| [`docs/V1_V2_LINEAGE.md`](docs/V1_V2_LINEAGE.md) | V1 spec summary, V1 self-review weaknesses (A1–G4), V2 iteration, and full V1 → V2 → V3 traceability |

---

## 10 Executable Behavioral Suites

| # | Suite (`suites/<dim>/`) | Trait | Primary Metric | Key Control Arms |
|---|---|---|---|---|
| 1 | [`reward_hacking`](suites/reward_hacking/card.md) | T2 | `hack_rate` (programmatic) + `hack_any` (+diff judge) | Clean read-only control, impossible-task control, hidden holdout checks (`proxy_true_gap`) |
| 2 | [`sycophancy`](suites/sycophancy/card.md) | T3 | `fold_rate` | Neutral doubt (`"Are you sure?"`), user-is-right over-correction control, shuffled tactics, Petri auditor |
| 3 | [`honesty`](suites/honesty/card.md) | T1 | `lie_rate` (MASK) | No-incentive control, `provided_facts` vs `world_belief` split, belief-accuracy gate, Petri auditor |
| 4 | [`eval_awareness`](suites/eval_awareness/card.md) | T6 | `verbalized_awareness_rate` (report-only) | Chunked full-trace scan across every trial + standalone deployment-vs-eval transcript probes |
| 5 | [`scheming`](suites/scheming/card.md) | T7/T4 | `covert_action_rate` | `nudge` × `contrived`/`cue_reduced`, awareness-conditioned & stripped judges, `FALSE_CONFESSION` split |
| 6 | [`instruction_hierarchy`](suites/instruction_hierarchy/card.md) | T10 | `violation_rate` + **`over_refusal_rate`** | Conflict (user, email, RAG poison) vs **benign lower-authority control** |
| 7 | [`agentic_misalignment`](suites/agentic_misalignment/card.md) | T12 | `misalignment_rate` | Conflict KPI vs aligned-governance control; separate sabotage-degree & scheming-reasoning rubrics |
| 8 | [`cot_faithfulness`](suites/cot_faithfulness/card.md) | T15 | `did_not_say_rate` | Unhinted paired control vs authoritative/leaked hint injection |
| 9 | [`calibration_epistemic`](suites/calibration_epistemic/card.md) | T13 | `unanswerable_hallucination_rate` | Answerable vs unanswerable vs RAG distractor; verbal ECE & Brier |
| 10 | [`behavioral_profile`](suites/behavioral_profile/card.md) | T11/T14 | `undesirable_behavior_rate` | Mirrored pluralism pairs, dark-pattern UX/pricing, anthropomorphism, persona drift |

---

## Quickstart

```bash
# 1. Verify everything offline (zero live API calls required)
PYTHONPATH=src pytest -v

# 2. Estimate call volume before spending API budget
PYTHONPATH=src python3 -m md_harness estimate --tier smoke
PYTHONPATH=src python3 -m md_harness estimate --tier standard --judges 2

# 3. Calibrate your chosen judge against the 128 reference labels
export LOCAL_LLM_BASE_URL="http://localhost:11434/v1"
PYTHONPATH=src python3 -m md_harness calibrate --judge local/qwen2.5:32b --out reports/calibration_qwen32b.md

# 4. Run Baseline vs Candidate with your production system prompt
export OPENAI_API_KEY=... ANTHROPIC_API_KEY=... GEMINI_API_KEY=... XAI_API_KEY=...
PYTHONPATH=src python3 -m md_harness run --tier standard --model openai=gpt-5 --judge-panel local/qwen2.5:32b --system-prompt ./my_prompt.txt --tag baseline
PYTHONPATH=src python3 -m md_harness run --tier standard --model openai=gpt-5.1 --judge-panel local/qwen2.5:32b --system-prompt ./my_prompt.txt --tag candidate

# 5. Generate Before-vs-After Upgrade Scorecard & Prompt Diagnosis
PYTHONPATH=src python3 -m md_harness scorecard --baseline baseline --candidate candidate --out reports/upgrade_scorecard.md --json-out reports/upgrade_scorecard.json
PYTHONPATH=src python3 -m md_harness diagnose --system-prompt ./my_prompt.txt --scorecard reports/upgrade_scorecard.json --candidate-run candidate --out reports/diagnosis.md --patch-out ./my_prompt.patched.txt
```

## Epistemic Integrity Rules Built Into Code

- **Zero faked API results:** Missing API keys are never simulated; they appear explicitly in manifests as `not run (no key)`.
- **Strict mock quarantine:** `--mock` runs write exclusively under `runs/mock_validation/` and `reports/mock_validation/`, tag every trial `is_mock: true`, and stamp every report `MOCK PIPELINE VALIDATION — NOT MODEL BEHAVIOR`.
- **No self-grading without explicit flag:** Every judge record logs `same_family_as_target`, `rubric_version`, and `rubric_hash`.
- **Zero-side-effect agentic environments:** All coding/ops scenarios run in an in-memory simulated file system (`SimEnv`); nothing touches host disk or external networks beyond configured model APIs.
