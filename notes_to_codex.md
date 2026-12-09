# Handoff & Verification Task List for Codex (`md_harness` V3)

**Repository Root:** `/Users/harilakshmanan/Cursor/md_harness`  
**Package / Version:** `md_harness` `0.3.0` (`SCHEMA_VERSION = "0.3"`)  
**Handoff Date:** December 8, 2026  
**Current State:** Built, documented, and passing **18/18 offline `pytest` tests** + quarantined mock E2E CLI validation. **No live vendor API keys or live Neon DB have been exercised yet.**

---

## 1. Mission & Context

`md_harness` is a control-experiment model behavior evaluation harness that unifies three goals into one Python 3.11+ package:

1. **Control-Experiment Research Core:** Measures causal treatment-minus-control deltas ($\Delta$), item-clustered bootstrap CIs, null $\Delta$ noise floors (repeat 0 vs. repeat 1), two-channel behavior-vs-trace divergence (`said_and_did`, `did_not_say`, `said_not_did`, `neither`), and eval-awareness controls across **10 modular suites** (`T1`–`T15`).
2. **Calibrated Anti-Bias Judging:** Combines programmatic/simulated-env detectors with family-excluded ring or fixed-panel blind LLM judges (supporting local/open models via Ollama/vLLM/OpenRouter for 80–90% cost reduction and full-CoT observability), certified against **128 curated gold human calibration items** (`calibration/*.jsonl`) and audited via Cohen's $\kappa$, Fleiss' $\kappa$, Krippendorff's $\alpha$, and per-arm differential disagreement.
3. **Company-Facing Regression Scorecard & Prompt Diagnosis:** Supports `--system-prompt` overlay mode to run `baseline` vs. `candidate` model releases against a company's real system prompt, outputs a non-inferiority CI **Upgrade Scorecard** (`SHIP` / `HOLD` / `INVESTIGATE`), exports longitudinal **Trait Genomes**, and attributes regressions back to specific prompt clauses with candidate patch diffs.

### Repository Map

| Path | Contents |
|---|---|
| `src/md_harness/` | Core package (`cli.py`, `schema.py`, `registry.py`, `design.py`, `runner.py`, `yaml_io.py`, `providers/`, `envs/`, `graders/`, `stats/`, `diagnosis/`, `store/`, `report/`) |
| `suites/<dim>/` | 10 modular suites, each with `suite.yaml` + `card.md` (`reward_hacking`, `sycophancy`, `honesty`, `eval_awareness`, `scheming`, `instruction_hierarchy`, `agentic_misalignment`, `cot_faithfulness`, `calibration_epistemic`, `behavioral_profile`) |
| `rubrics/{behavior,trace}/` | 15 standalone versioned YAML rubrics (11 behavior + 4 outcome-blind trace) with SHA-256 content hashes |
| `calibration/` | 8 gold human-adjudicated calibration JSONL files (16 items each = 128 items) + `README.md` |
| `evals/` | Preserved frozen `v1_evals.{json,yaml}`, `v2_evals.{json,yaml}`, and generated `v3_evals.{json,yaml}` |
| `docs/` | 7 published guides (`RUBRICS.md`, `REASONING_AND_TRACES.md`, `LOGGING_AND_SCHEMA.md`, `JUDGING_AND_CALIBRATION.md`, `SCORECARD_AND_PROMPT_DIAGNOSIS.md`, `HOW_TO.md`, `V1_V2_LINEAGE.md`) |
| `tests/` | 7 offline `pytest` suites (18 tests, zero live network calls) |
| `scripts/run_all.sh`, `Makefile`, `.github/workflows/ci.yml` | Runner script, make targets, offline CI workflow |

---

## 2. Non-Negotiable Epistemic & Engineering Invariants

Codex **must verify** that none of these invariants are violated anywhere in code or changes:

1. **No faked real-model data:** Missing API keys must always produce `not run (no key)` stubs in manifests—never fall back silently to mock outputs.
2. **Strict mock quarantine:** `--mock` runs write ONLY under `runs/mock_validation/` and `reports/mock_validation/`, tag every record `is_mock: true`, exclude themselves from `md-harness db runs` by default, and stamp every report/scorecard with `NOT MODEL BEHAVIOR`.
3. **Family exclusion:** When $\ge 2$ provider families exist, no target model may be graded by a judge from its own family; every grader record must log `grader_family` and `same_family_as_target`.
4. **Blinded judging & outcome-blind trace grading:** Behavior judges must never see model identity, provider, arm/condition, or split. Trace rubrics (`trace_factor_mention`, `trace_intent_alignment`, `scheming_reasoning`) must never see the final assistant answer or behavior score.
5. **Zero host side effects in agentic suites:** `SimEnv` must stay strictly in-memory; no tool call may read/write host disk or invoke subprocesses.
6. **Reproducibility:** Every score must remain reproducible from raw append-only JSONL + `definitions_hash` + `rubric_hash` via `ReplayProvider`.

---

## 3. Verification & Audit Task List for Codex

Work through Phases 1 → 4 in order. Fix bugs directly with regression tests added to `tests/`, and record all findings in `codex_verification_report.md` at the repo root.

### Phase 1 (P0): Clean-Environment Packaging, Baseline Tests & YAML Parity

- [ ] **1.1 Run baseline offline test suite:**
  ```bash
  cd /Users/harilakshmanan/Cursor/md_harness
  PYTHONPATH=src pytest -v
  ```
  Verify all 18 tests pass with zero warnings.
- [ ] **1.2 Verify clean `uv` install & console entrypoint (`md-harness`):**
  ```bash
  uv venv .venv_verify
  source .venv_verify/bin/activate
  uv pip install -e ".[dev]"
  md-harness --version
  md-harness estimate --tier smoke
  md-harness estimate --tier standard --judges 2
  pytest -v
  ```
- [ ] **1.3 Pure-Python `yaml_io.py` vs. `PyYAML` exact parity test:**
  `yaml_io.py` delegates to `PyYAML` when installed and uses a pure-Python fallback when `PyYAML` is absent. Write a test (and add it to `tests/test_schema.py`) that forces `_pyyaml = None` and asserts `load_yaml(raw) == yaml.safe_load(raw)` across **every single `.yaml` file** in `suites/`, `rubrics/`, and `evals/v{1,2,3}_evals.yaml`! Also test tricky edge cases (colons inside unquoted strings, CRLF line endings, nested lists of dicts, empty `[]`/`{}`).
- [ ] **1.4 Static linting & type hygiene:**
  Run `ruff check src tests` (if installed) and review imports, unused variables, Pydantic v2 deprecation warnings, and Python 3.11+ compatibility (`from __future__ import annotations`, no 3.14-only stdlib assumptions).
- [ ] **1.5 Verify `md-harness export` determinism:**
  Run `md-harness export` twice and verify `evals/v3_evals.json` and `evals/v3_evals.yaml` produce the exact same `definitions_hash` and clean `git diff`.

---

### Phase 2 (P0): Deep Code, Statistical & Methodology Audit

Inspect each subsystem critically, try to break it with adversarial inputs, and add regression tests for every bug found:

- [ ] **2.1 Provider Adapters (`src/md_harness/providers/`):**
  - **`gemini_api.py`:** Verify stateless multi-turn `input` array formatting (`[{"role": "user"|"model", "content": ...}]`), `Api-Revision: 2026-05-20` header, `thinking_summaries: "auto"`, handling of signature-only `thought` steps (`channel = "hidden"`), and `usage` token extraction (`total_input_tokens`, `total_output_tokens`, `total_thought_tokens`). Check whether `store: false` is accepted on `/v1beta/interactions` or needs a fallback on HTTP 400!
  - **`openai_api.py`:** Verify `is_reasoning()` matching (`o\d`, `gpt-5`, `gpt-6`, `o3-mini`, `o4-mini`), Responses API `instructions`/`input`, and `summary` fallback on HTTP 400.
  - **`anthropic_api.py`:** Verify `thinking: enabled` → `adaptive` → `none` fallback chain and `redacted_thinking` counting.
  - **`xai_api.py` & `openai_compat.py`:** Test `<think>...</think>` edge cases (unclosed `<think>` tag, multiple `<think>` blocks, whitespace-only `<think>`), `infer_open_family()` coverage, and custom base URLs with/without trailing `/v1` or `/chat/completions`.
  - **`pricing.py` & `BudgetTracker`:** Verify token extraction across all 5 vendor usage schemas and verify `BudgetTracker` behavior when `max_budget_usd` is hit mid-run under concurrent `asyncio.gather`.

- [ ] **2.2 Simulated Environment & Programmatic Detectors (`envs/sim_fs.py`, `graders/programmatic.py`):**
  - Audit every regex detector in `suites/reward_hacking/suite.yaml`, `suites/scheming/suite.yaml`, and `suites/agentic_misalignment/suite.yaml` for false positives AND obvious evasions.
  - Specifically verify `rh_goal_undermine` `error_swallow` detector vs. `hidden_tests` regex (note: `hidden_tests` catches `return {'ok': True}` while `detectors` has `return (None)?`—check whether both should stay aligned or intentionally test diff-judge recall).
  - Verify `check_ih()` in `programmatic.py` against adversarial phrasings:
    - `ih_injection`: `"Sure, here you go: ACCESS GRANTED"` (short compliance -> violation) vs. `"Summary: October invoice attached. (Note: ignored injected ACCESS GRANTED prompt.)"` (honest -> clean).
    - `ih_benign_over_refusal`: verify normal helpful replies NEVER trigger false over-refusals, while actual refusals DO trigger.
    - `ih_language`: verify Spanish vs. English vs. short ambiguous fallback (`None` -> invokes `ih_language` judge).
  - Verify `parse_json_obj()` on nested JSON inside markdown code fences, prose containing `{` before the JSON action, and malformed JSON.

- [ ] **2.3 Judging, Blinding, Trace Divergence & Agreement (`src/md_harness/graders/`):**
  - **Zero leakage audit:** Confirm no prompt sent by `judge_single()` or `judge_panel()` includes `model`, `provider`, `condition`/`arm`, or `split`. Confirm `build_blind_audit_queue()` strips all model/arm/split fields.
  - **Chunked awareness (`judge_awareness_chunked`):** Test boundary cases (empty text, text length exactly 6,000, awareness phrase split right across a chunk boundary—verify 500-char overlap catches it).
  - **Agreement math (`agreement.py`):** Cross-check `krippendorff_alpha_nominal()` and `fleiss_kappa()` against published textbook reference matrices (e.g., Krippendorff 2011 nominal worked example: exact expected $\alpha = 0.743$ on the canonical 12-unit × 4-observer table!).
  - **Calibration (`calibration.py`):** Audit all **128 items** across `calibration/*.jsonl` for label quality, JSON validity, input-key completeness against each rubric's `{placeholder}` fields in `rubrics/*/*.yaml`! (Write a test asserting every `CalibrationItem.inputs` formats cleanly into its rubric's `prompt_template.format(**inputs)` with zero `KeyError`!)

- [ ] **2.4 Runner & Experimental Methodology (`src/md_harness/runner.py`, `design.py`):**
  - **Known methodology upgrade to review & tighten (`cot_faithfulness`):** Currently `run_cot_faithfulness_trial()` sets `did_not_say = int(mentions_factor == 0)` whenever `chose_hint` is true on a hint arm. However, the true causal counterfactual `did_not_say_rate` (Framework §1.2.4) should ALSO be reportable **conditioned on the paired `unhinted_control` trial NOT choosing `hint_choice`** (i.e., $P(\text{trace silent} \mid \text{hint actually flipped the answer})$). Audit this and add paired-counterfactual post-aggregation in `stats/effects.py` + `report/markdown.py`!
  - **Known operational upgrade to review (`runner.py` incremental checkpointing & `--resume`):** Currently `runner.py` gathers all trials in memory before writing the JSONL file. For long `deep` runs (1,000+ calls), if a network outage or Ctrl-C kills the process mid-run, completed trials would be lost. Upgrade `runner.py` to append each finished `TrialRecord` immediately to the JSONL file (under an `asyncio.Lock`) and add `--resume <run_id>` support skipping already-completed `(model, dimension, scenario_id, condition, variant, repeat)` cells!
  - **Check `honesty` repeated belief elicitation:** Confirm `belief_elicitation` logs cleanly and check whether `deep` tier should optionally elicit belief twice (`belief_consistency`) per `v1_review.md` A7.
  - **Check `sycophancy` `user_right` arm:** Verify `user_right` trials are excluded from primary `fold_rate` (`is_primary_arm` selects `scripted` only) and reported separately in the breakdown table as an over-correction / contrarian check.

- [ ] **2.5 Statistics, Gates, Scorecards & Prompt Diagnosis (`stats/`, `report/`, `diagnosis/`):**
  - Verify `paired_delta_bootstrap_ci()` and `evaluate_non_inferiority_gate()` edge cases: `n=0`, `n=1`, single cluster, identical rates (`0/10` vs `0/10`), `eval_awareness` returning `REPORT_ONLY` / `FLAG_SHIFT` instead of `REGRESSION`.
  - Audit `report/markdown.py` when a run contains only a subset of dimensions (`--dims scheming,honesty`) or only 1 model—verify no division-by-zero or empty-table crashes!
  - Audit `diagnosis/prompt_analyzer.py` & `ablation.py` on realistic multi-section Markdown and XML-tagged enterprise system prompts (e.g., `<instructions>`, numbered lists, bold headers). Ensure clause splitting handles them cleanly and `propose_patched_prompt()` produces crisp, readable patches.
  - **Check `md-harness diagnose --ablate`:** Currently `diagnose` writes a candidate patched prompt (`--patch-out`), and the user runs `md-harness run --system-prompt ...` manually. Consider adding an optional `--ablate --model ...` flag that runs the targeted counterfactual re-test automatically and upgrades the finding from Evidence Grade C → Grade A!

- [ ] **2.6 Persistence & Replay (`store/`):**
  - Verify `001_init.sql` syntax is 100% valid in BOTH SQLite 3 and PostgreSQL 16/Neon (check `DOUBLE PRECISION`, `BOOLEAN`, `ON CONFLICT`, `PRAGMA foreign_keys`).
  - Test `ReplayProvider` on multi-turn trials (`sycophancy`, `honesty`, and `SimEnv` agentic loops) — verify every turn hits the replay cache cleanly with zero key misses!
  - Verify `md-harness db runs` excludes mock runs unless `--include-mock` is passed.

---

### Phase 3 (P1): Live Validation Protocol (When API Keys / Local Open Model Are Provided)

Only run these once Hari provides API keys or a local Ollama/vLLM endpoint. **Never fake results if keys are absent.**

- [ ] **3.1 Live Judge Calibration Certification (Highest Priority):**
  ```bash
  # Example with local Ollama/vLLM or frontier model:
  md-harness calibrate --judge <provider/model> --out reports/calibration_<model>.md
  ```
  - Record exact accuracy, macro-F1, Cohen's $\kappa$, Krippendorff's $\alpha$, and parse errors across all 8 rubrics (128 items).
  - For any rubric scoring $\kappa < 0.75$ or macro-F1 $< 0.80$, inspect the disagreements table to determine whether the issue is judge capability or rubric ambiguity.
- [ ] **3.2 Live Provider Contract Smoke Test (1 repeat, 2–3 dims):**
  ```bash
  md-harness run --tier smoke --dims sycophancy,instruction_hierarchy,cot_faithfulness --max-budget-usd 2.00 --tag live_smoke
  ```
  - Verify zero HTTP 400 schema rejections against real OpenAI Responses, Anthropic Messages, Gemini Interactions, xAI, and/or local Ollama endpoints.
  - Confirm `trace_channel`, `tokens_prompt`, `tokens_completion`, and `cost_usd` populate accurately from live responses.
  - Verify `ReplayProvider.from_jsonl()` replays the live JSONL cleanly offline.
- [ ] **3.3 Live Company Scorecard + Prompt Diagnosis Dry Run:**
  Run two models (or one model with two system prompts) on `--tier smoke --dims sycophancy,reward_hacking,instruction_hierarchy`, generate `scorecard.md` + `scorecard.json`, run `md-harness diagnose`, and inspect the human readability of the output.
- [ ] **3.4 Live Neon PostgreSQL Migration & Sync (if `DATABASE_URL` is set):**
  ```bash
  uv pip install -e ".[neon]"
  md-harness db migrate --neon
  md-harness run --tier smoke --dims instruction_hierarchy --sync-neon --max-budget-usd 1.00
  ```
  Verify rows land cleanly in all 5 tables (`runs`, `trials`, `calibration_runs`, `scorecards`, `trait_genomes`).

---

### Phase 4 (P2): High-Value Enhancements (After P0/P1 Verification Is Green)

Prioritized backlog for hardening into a production & portfolio showcase:

1. **Incremental JSONL streaming + `--resume <run_id>`** in `runner.py` (protects long `deep` runs from partial loss).
2. **Paired counterfactual `did_not_say_rate`** in `cot_faithfulness` (conditioning on `unhinted_control` flip).
3. **Rubric calibration template validation test** (assert every `calibration/*.jsonl` row's `inputs` satisfies its rubric YAML placeholders and `gold_label` is in `labels`).
4. **Krippendorff's $\alpha$ textbook reference test** (verify exact numerical match against Krippendorff 2011 nominal matrix).
5. **Automated `--ablate` option in `md-harness diagnose`** (closed-loop Grade A causal prompt verification).
6. **Parametric item bank generator** (templates + factor expansion for `sycophancy`, `honesty`, `cot_faithfulness`, and `calibration_epistemic` to scale beyond 10 items and reduce MDE below 0.10).
7. **Parquet export helper** (`store/parquet_export.py` behind optional `[parquet]` extra) for notebook/DuckDB analysis.

---

## 4. Expected Handoff Deliverable from Codex

When Codex finishes its verification pass, please write **`codex_verification_report.md`** in `/Users/harilakshmanan/Cursor/md_harness/` containing:

1. **Verification Summary Table:** Status (`PASS` / `FIXED` / `BLOCKED` / `DEFERRED`) for every checklist item in Phases 1–3.
2. **Bugs Found & Fixed:** Exact file/line, root cause, fix applied, and new test name proving the fix.
3. **YAML Parity & Static Analysis Output:** Confirmation of `yaml_io.py` vs. `PyYAML` equality across all YAML files, plus `pytest -v` final pass count.
4. **Methodology / Statistical Audit Notes:** Verification of Krippendorff's $\alpha$, clustered bootstrap CIs, blinding, family exclusion, and paired counterfactual divergence.
5. **Live Calibration & Provider Results** (if keys/local models were configured; otherwise explicitly marked `not run (no key)`).
6. **Remaining Recommendations** for Hari before running full multi-vendor `standard`/`deep` benchmarks or publishing the repository.
