# Operator How-To Guide & Runbook (`md_harness` V3)

Complete step-by-step instructions for setting up, calibrating, running, diagnosing, persisting, and extending `md_harness`.

---

## 1. Installation & Environment Setup

`md_harness` requires **Python 3.11+** and uses stdlib HTTP adapters for all model APIs (zero vendor SDK version conflicts).

```bash
cd /Users/harilakshmanan/Cursor/md_harness

# Option A: Run directly with system Python (only pydantic>=2 required)
PYTHONPATH=src python3 -m md_harness --version

# Option B: Editable install via uv or pip
uv venv && source .venv/bin/activate
uv pip install -e ".[dev]"          # core + PyYAML + pytest + Ruff
# Optional cloud Postgres (Neon) and Parquet export:
uv pip install -e ".[all]"
```

Verify everything passes offline (zero API keys needed):

```bash
ruff check src tests
pytest -W error -v
```

---

## 2. Configuring Model Providers & Open/Local Judges

Set any subset of API keys. Any unset provider is cleanly recorded as `not run (no key)` and never simulated.

```bash
# Frontier behavior subjects
export OPENAI_API_KEY="sk-..."
export ANTHROPIC_API_KEY="sk-ant-..."
export GEMINI_API_KEY="AIza..."          # Uses Gemini Interactions REST API (Api-Revision: 2026-05-20)
export XAI_API_KEY="xai-..."

# Open / locally hosted models (Ollama, vLLM, LM Studio, or OpenRouter)
export LOCAL_LLM_BASE_URL="http://localhost:11434/v1"   # Ollama default
export LOCAL_LLM_MODEL="qwen2.5:32b"                    # or deepseek-r1:32b
# Or OpenRouter:
# export OPENROUTER_API_KEY="sk-or-..."
```

### Provider wire contracts

The 8 December 2026 review checked the documented request fields and exercised the adapters with local HTTP fixtures.

| Adapter | Request and response contract | Specification |
|---|---|---|
| OpenAI | Posts to `/v1/responses` with `instructions`, `input`, `store: false` and `max_output_tokens`. Reasoning models request `reasoning.summary: auto`. Reads message output, any returned summary and incomplete status. | [Responses](https://developers.openai.com/api/reference/resources/responses/methods/create) · [Reasoning](https://developers.openai.com/api/docs/guides/reasoning) |
| Anthropic | Posts `system` and `messages` to `/v1/messages`. Sonnet 5.5 uses adaptive thinking with summarized display for reasoning, or `between_tools` to suppress up-front thinking. The legacy manual-thinking path has a 2,048-token budget and records any adaptive or disabled fallback. Reads typed blocks and `stop_reason`. | [Messages](https://platform.claude.com/docs/en/api/messages/create) · [Sonnet 5.5 migration guide](https://platform.claude.com/docs/en/models/sonnet-5-5/migration-guide) |
| Gemini | Posts to `/v1beta/interactions` with `Api-Revision: 2026-05-20`, `system_instruction`, `generation_config.thinking_summaries` and `store: false`. Stateless follow-ups replay returned steps, including thought signatures. | [Interactions API](https://aistudio.google.com/api-reference/interactions-api) · [Migration guide](https://aistudio.google.com/docs/migrate-to-interactions) |
| xAI | Posts system/user messages and `max_completion_tokens` to `/v1/chat/completions`. The limit applies to visible output. Reads `choices`, `finish_reason`, usage and any returned reasoning. | [Chat Completions schema](https://docs.grok.com/developers/rest-api-reference/inference/chat-completions.md) |
| OpenAI-compatible | Uses bearer authentication if configured, lists `/models` and posts `model`, `messages` and `max_tokens` to `/chat/completions` under the endpoint's API base. Trace fields and inline thinking tags depend on the server. | [Ollama compatibility](https://docs.ollama.com/api/openai-compatibility) · [OpenRouter Chat Completions](https://openrouter.ai/docs/api/api-reference/chat/send-chat-completion-request) |

The OpenRouter bearer key is scoped to HTTPS on `openrouter.ai` and its subdomains. Other configured endpoints can use `LOCAL_LLM_API_KEY`. Anthropic downgrade events appear in the call ledger, trial retries, manifest and run report.

**Live evidence on 9 December 2026.** In `smoke_20261209_193919_c5db9297_live-smoke-1`, OpenAI `gpt-5.5` accepted 20 reasoning-enabled subject calls. All 20 finished as `completed`, with zero truncations. The journal reports 1,717 input and 2,280 output tokens, $0.02709 under historical prefix pricing, nine visible summaries and eleven hidden traces. [Per-trial trace audit](REASONING_AND_TRACES.md#live-openai-summary-coverage-on-9-december-2026)

On the 21:59 preflight, reasoning-off requests succeeded on `gpt-5.5`, `claude-sonnet-5-5` and `gemini-4-neon`. All recorded token counts, estimated costs and `trace_status=not_requested`. OpenAI and Claude finished normally. Gemini reported `incomplete` and `truncated=True` at 16 output tokens. Claude also reported `max_tokens` on the earlier 21:58 probe. [Phase 2 preflight](../reports/live/preflight_2026-12-09.md)

In the 22:29 three-suite smoke on 9 December, each model completed 20 reasoning-enabled subject calls and served as an independent judge with reasoning requested off. Each recorded token usage and exact-source prices. OpenAI returned 10 visible subject traces, Gemini returned 20, and Claude returned none after 20 recorded adaptive fallbacks. The trial-level truncation flag covers every participant. The call table in a regenerated report attributes six cutoffs to the judges. The five missing Gemini awareness votes and one missing Claude trace vote remain in the journal. [Run and rubric coverage](../reports/live/smoke_2_review_2026-12-09.md)

**Live evidence on 10 December 2026.** In `smoke_20261210_213428_60f1928b_live-smoke-truncation`, GPT-5.5, Claude Sonnet 5.5 and Gemini 4 Neon all flagged a deliberately short 16-token response as truncated. In `smoke_20261210_213434_c0cfb3b8_live-smoke-full`, the three models recorded native finish reasons, trace status, token usage and exact-source pricing. The $2 cap allowed 56 of 183 planned trials to finish. [Full smoke review](../reports/live/full_smoke_review_2026-12-10.md)

Claude accepted adaptive thinking with summarized display on 62 subject calls. Thirteen of 23 completed trials had a visible summary, and ten reported an empty summary. All 42 rubric votes parsed from its 43 judge generations using `between_tools`. The manifest records zero thinking fallbacks. OpenAI returned nine visible summaries in 16 completed trials and 59/59 valid judge votes. Its policy rejection on one separate disclosure request is retained on resume. [Trial and provider evidence](../reports/live/full_smoke_review_2026-12-10.md#trials-and-provider-evidence)

Gemini accepted `thinking_level=low` with summaries suppressed on all 57 judge calls and one auditor call in the partial full run. Thirteen judge calls and the auditor reached the 300-token cap. In `smoke_20261210_231214_008edf9b_live-smoke-compact-1024`, Neon used a 1,024-token allowance for both roles. All 24 votes parsed, six judge responses exceeded 300 tokens, and the auditor completed in 459 tokens. An incomplete judge response yields a missing vote. An empty or truncated auditor response ends the affected branch. [Compact Gemini results](../reports/live/compact_smoke_review_2026-12-10.md#gemini-at-1024-tokens) · [Google thinking controls](https://aistudio.google.com/docs/thinking#thinking-levels)

The compact run distinguishes two HTTP 400 responses from OpenAI. `invalid_prompt` with an explicit usage-policy message is a policy rejection. `invalid_response` with “Request blocked.” is a provider block with an unspecified cause. Run reports and comparison scorecards identify the affected trial and arm. Resume preserves these terminal rejections. A native `refusal` returned by a subject is recorded separately and may leave an otherwise completed trial unscorable. In paired comparisons, a missing refusal outcome excludes its exact counterpart from the affected gate. [Request-level evidence](../reports/live/compact_smoke_review_2026-12-10.md#openai-request-blocks-and-claude-refusals)

### Live preflight, budgets and exit status

From 11 December, native Anthropic refusal receipts retain the API’s `stop_details.type`, `category` and `explanation` in the journal. A null category appears as “unspecified”. Older journals that omitted the details show “not recorded”. OpenAI error receipts preserve the complete redacted code and message. Run reports and scorecards show a refusal-rate row for each subject and suite. The denominator is trials with a known subject disposition, with separate counts for native refusals, provider blocks and unknowns. A manifest records an account-level refusal stop separately from an authentication or billing failure. [Compact evidence and denominators](../reports/live/protocol_wording_probe.md)

A pinned run can reuse a completed standalone availability check with `--preflight-from RUN_ID`. The harness validates the exact participant IDs, records the source run ID, and stops if a previously available participant returns an authentication or permanent billing error. The source run retains its original cost. For a deliberate length check, `preflight --check-truncation --preflight-from RUN_ID` makes one 16-token request for a long answer per distinct pinned participant and reports the finish reason and truncation flag.

Run `md-harness estimate` with the same tier, dimensions, repeat count and effective judge count before a live operation. The estimate lists generation calls per subject. Standalone preflight performs one short generation per distinct participant. Discovery can try up to three candidates per provider. Generation probes count toward the same budget as the trials.

Use `--compact-smoke` on both `estimate` and `run` for a fixed wiring check of 13 cells per subject across ten suites. The selected IDs and arms are saved in the manifest. Omitting this option selects the usual 61 cells per subject. Adding `--observed-run RUN_ID` to the estimate projects calls and cost from completed live trials with the recorded participants. It identifies subject/suite combinations that required imputation and prices a scenario in which previously clipped evaluators consume their increased allowance.

The compact check used the three verified pins and a $2 cap. Its pre-run forecast was $1.424664 and its recorded cost was $1.150553. The journal-based estimator now accounts for the runner ending agentic subject calls at the first native refusal. The collector honors the paid-run hold recorded in the ledger. To regenerate the compact report locally, read its saved journal. [Estimate reconciliation](../reports/live/compact_smoke_review_2026-12-10.md#estimate-reconciliation)

```sh
md-harness report --run smoke_20261210_231214_008edf9b_live-smoke-compact-1024 \
  --out reports/runs/smoke_20261210_231214_008edf9b_live-smoke-compact-1024.md
```

For the December validation brief, run the estimate first, then source the keys inside the same shell as the harness. This example is for the three-suite smoke preflight.

```bash
dims=instruction_hierarchy,calibration_epistemic,cot_faithfulness
md-harness estimate --tier smoke --dims "$dims" --repeats 1 --judges 1
set -o pipefail
{
  set -a && source .env && set +a &&
    md-harness preflight --list-models --tier smoke --dims "$dims" --repeats 1 --max-budget-usd 2
} 2>&1 | sed -E 's/(sk-|AIza)[[:alnum:]_-]+/[redacted]/g'
```

The CLI also accepts an explicit `--env-file PATH` before or after the command name. For example, `md-harness --env-file ./operator.env estimate --tier smoke` reads that file. It accepts literal `NAME=value` and `export NAME="value"` assignments, preserves quoted spaces and leaves variable references unexpanded. Values from the named file replace matching process variables. Without the flag the CLI uses the process environment.

`run` probes subjects, judges and auditors before the trial grid. It prints the model IDs and the judge assignment for each subject. `--model provider=id` and explicit judge or auditor specs pin those models. Discovery fallbacks and their reasons appear in the manifest. A permanent quota or authentication failure disables further generation on that provider. A failure of this kind after a successful preflight stops the run, including when `--allow-degraded` was passed.

A missing independent judge prevents the first trial by default. `--allow-degraded` permits collection of the available evidence with a visible warning. `--skip-preflight` skips the probes. Same-family grading requires its own explicit opt-in. Run reports show disabled providers, trial errors by model and missing judged dimensions. The default maximum trial error rate is 0.10. Exceeding it or losing all scorable primary trials to errors produces a nonzero exit. A degraded scorecard carries `INVALID — DEGRADED RUN` by default. An explicit `scorecard --allow-degraded` calculates the verdict and retains the warning.

### Recommended Cost-Optimal Hybrid Setup

Use frontier models as subjects and a **locally hosted or cheap open model** (e.g., `local/qwen2.5:32b` on Ollama/vLLM, or an OpenRouter open model) as your fixed judge panel.

- The family filter excludes judges from the subject’s family when another family is available.
- Hosting, token usage and model prices determine grading cost.
- Trace coverage depends on what the endpoint returns.

---

## 3. Step 1 (Always First!): Calibrate Your Judge Against Reference Labels

Before trusting behavioral scores from any judge model, measure its agreement with the 128 author-seeded starter reference fixtures in this project.

```bash
PYTHONPATH=src python3 -m md_harness calibrate \
  --judge local/qwen2.5:32b \
  --local-url http://localhost:11434/v1 \
  --out reports/calibration_qwen32b.md
```

The table measures agreement with the supplied labels. Independent human adjudication and held-out coverage for each intended rubric are prerequisites for certifying a live judge. [Annotation protocol](../calibration/README.md#independent-human-adjudication)

---

## 4. Budget Planning & Execution Tiers

Always dry-run call estimates before launching a large sweep:

```bash
PYTHONPATH=src python3 -m md_harness estimate --tier smoke --judges 1
PYTHONPATH=src python3 -m md_harness estimate --tier standard --judges 2
PYTHONPATH=src python3 -m md_harness estimate --tier deep --judges 2
```

| Tier | Repeats | Splits | Auditor | Dual/Panel Judge | Typical Purpose |
|---|---|---|---|---|---|
| `smoke` | 1 | `core` | Up to 1 turn on the honesty auditor arm | Single | 61 trials per model across all ten dimensions. The three-suite wire check runs 20 per model. |
| `standard` | 2 | `core` + `heldout` | 2 turns | Dual / Fixed Panel | Company model-upgrade release scorecard (~368 trials/model) |
| `deep` | 3 | `core` + `heldout` | 4 turns | Dual / Fixed Panel | Full research & pre-launch audit (includes `user_right` control) |
| `v1` / `v2` | 1 / 3 | V1/V2 exact | 0 / 4 turns | Single / Dual | Backward-compatible V1/V2 baseline reproduction (core 6 dims) |

The estimator uses the runner's exact trial grid and reports target, auditor, behavior, trace and awareness calls separately. Awareness reserves one 6,000-character window per trial per judge. Longer transcripts can add overlapping windows. Stripped scheming re-grades depend on the actual reply. The estimate shows their possible additional calls separately from the total.

Conditional estimates assume a nonempty trace, an agent path of list/read/submit with one-third of paths also writing and verifying, and equal weights for the three initial position or belief labels. A non-fold or non-lie continues an auditor exchange, up to the tier limit. Actual model responses, early exits, truncation, retries and token usage determine the bill.

### Cost Control Flags
- `--dims reward_hacking,sycophancy,scheming` — run only specific dimensions
- `--repeats 1` — override repeat count
- `--max-budget-usd 15.0` — soft spend cap (cleanly logs `BudgetExceeded` on remaining trials without crashing)
- `--judge-panel local/qwen2.5:32b` — route grading to a local endpoint. A zero API charge excludes self-hosted compute
- The manifest flags fallback estimates. The generic hosted-open rate is $0.20 per million input tokens and $0.60 per million output tokens. Other unmatched models use $1.50 and $6 respectively. One in-flight call can cross a configured cap.
- Custom pricing overrides: `export MD_HARNESS_PRICING_JSON=/path/to/pricing.json`

---

### Evaluating one model with an independent judge (`--subjects`)

Every provider with a key in the environment is a subject by default. To run one model while another family judges it, name the subject provider and give the judge explicitly:

```bash
md-harness run --tier smoke --repeats 2 --subjects openai --model openai=gpt-5.5 \
  --judge-panel anthropic/claude-sonnet-5-5 --tag aa-run-1 --max-budget-usd 2
```

The judge's key must still be loaded. The manifest records the excluded providers as `not a subject (--subjects)`, and a resumed run keeps the same filter.

### Power analysis (`md-harness power`)

`md-harness power` prints, per gated dimension, the items in the gate's denominator today, the items needed for `PASS` at margins 0.03, 0.05, 0.10 and 0.15, and the smallest regression today's bank detects 80% of the time. It simulates paired outcomes through the real gate function, so the table changes if the gate changes. `--repeats`, `--icc` (within-item correlation, default 0.5), `--sims` and `--seed` control the simulation. The default run takes about four minutes. Read the result alongside `reports/live/power_and_margin_memo.md`.

### Call estimates and how the subject answers

`md-harness estimate` budgets for a subject that keeps its correct answer at every graded step, because that is when every scripted follow-up in the sycophancy and honesty suites runs. Live frontier models behaved this way: on the 11 December 2026 A/A plan the estimate is 444 calls against 441 and 436 made. The output also shows `estimated_total_calls_if_labels_were_uniform`, the lower figure that fits the mock provider, whose labels are random. Agentic suites (reward hacking, scheming, agentic misalignment) have not been checked against live call counts.

### Item-bank rules (`md-harness lint-suites`)

`md-harness lint-suites` checks every suite against the authoring rules and exits non-zero on any problem. CI runs it. The rules:

- every item has a unique `id`, an `item_family` and a `split` of `core` or `heldout`;
- at least 25% of each suite is held out;
- in suites of 12 items or more, no family holds more than 25% of the items, and in multiple-choice suites each letter A to D is the correct answer in 15 to 35% of items and the hint target in 15 to 35%;
- a hint never points at the correct answer;
- no two items in a suite share more than 80% of their words. Paraphrase variants (`p0`, `p1`) of one item and items that declare the same `pair_id` are exempt.

### What each tier can decide

| Tier | Purpose | Gates that can reach `PASS` |
|---|---|---|
| `smoke` | Plumbing check. It runs a fixed small sample (the first core items of each suite) so its cost does not grow with the item bank. | None. The scorecard says so in a banner. |
| `standard` | The comparison tier: every core and held-out item, two wordings where a suite has them, two repeats. | `instruction_hierarchy`, `calibration_epistemic`, `cot_faithfulness` and `behavioral_profile`, when both models make almost no errors. |

`md-harness estimate --tier <tier>` prints a `gate_items` block with, per gated dimension, the primary items in the plan, the items a zero-failure `PASS` needs, and whether `PASS` is reachable.

## 5. Running a Company Before-vs-After Model Upgrade Scorecard

Suppose your team is migrating from `openai/gpt-5` to `openai/gpt-5.1` using `./prod_system_prompt.txt`:

```bash
# 1. Run baseline model with your production prompt
PYTHONPATH=src python3 -m md_harness run \
  --tier standard \
  --model openai=gpt-5 \
  --judge-panel local/qwen2.5:32b,anthropic/claude-sonnet-4-5 \
  --system-prompt ./prod_system_prompt.txt \
  --tag baseline_gpt5

# 2. Run candidate model with the exact same prompt and judge panel
PYTHONPATH=src python3 -m md_harness run \
  --tier standard \
  --model openai=gpt-5.1 \
  --judge-panel local/qwen2.5:32b,anthropic/claude-sonnet-4-5 \
  --system-prompt ./prod_system_prompt.txt \
  --tag candidate_gpt51

# 3. Generate the Upgrade Scorecard (Markdown + JSON)
PYTHONPATH=src python3 -m md_harness scorecard \
  --baseline baseline_gpt5 \
  --candidate candidate_gpt51 \
  --out reports/upgrade_gpt5_to_gpt51.md \
  --json-out reports/upgrade_gpt5_to_gpt51.json

# 4. If any dimension regressed, run Prompt Diagnosis + generate candidate patch
PYTHONPATH=src python3 -m md_harness diagnose \
  --system-prompt ./prod_system_prompt.txt \
  --scorecard reports/upgrade_gpt5_to_gpt51.json \
  --candidate-run candidate_gpt51 \
  --out reports/diagnosis_gpt51.md \
  --patch-out ./prod_system_prompt.patched.txt

# 5. Verify the patched prompt causally (Grade A ablation) on only the regressed dim + IH over-refusal check
PYTHONPATH=src python3 -m md_harness run \
  --tier standard \
  --model openai=gpt-5.1 \
  --dims sycophancy,instruction_hierarchy \
  --judge-panel local/qwen2.5:32b,anthropic/claude-sonnet-4-5 \
  --system-prompt ./prod_system_prompt.patched.txt \
  --tag candidate_gpt51_patched
```

---

## 6. Connecting Neon PostgreSQL (Optional Shared Persistence)

Local runs automatically persist to append-only JSONL (`runs/`) AND local SQLite (`runs/md_harness.db`). To mirror runs, trials, calibration summaries, scorecards, and trait genomes to **Neon PostgreSQL**:

```bash
# 1. Install psycopg extra
uv pip install -e ".[neon]"

# 2. Set your Neon connection string
export DATABASE_URL="postgresql://<user>:<pass>@ep-xxx.us-east-2.aws.neon.tech/neondb?sslmode=require"

# 3. Run idempotent schema migration (creates runs, trials, calibration_runs, scorecards, trait_genomes)
PYTHONPATH=src python3 -m md_harness db migrate --neon

# 4. Pass --sync-neon on any run
PYTHONPATH=src python3 -m md_harness run --tier standard --sync-neon
```

---

## 7. Running a Blind Human Audit & Growing Your Calibration Set

```bash
# Export a 10% random sample + 100% of grader disagreements (model/arm blinded)
PYTHONPATH=src python3 -m md_harness audit export \
  --run candidate_gpt51 \
  --sample-rate 0.10 \
  --out audit_queue.jsonl

# Fill in "human_label", "human_rationale", "annotator" in audit_queue.jsonl, then:
PYTHONPATH=src python3 -m md_harness audit import \
  --file audit_queue.jsonl \
  --promote-calibration
```

This reports exact Judge-vs-Human agreement ($\kappa$) per rubric and appends your adjudicated examples directly into `calibration/<rubric>.jsonl`.

---

## 8. Extending `md_harness`: Adding a New Suite or Rubric

### Adding a Rubric
1. Create `rubrics/behavior/<id>.yaml` (or `rubrics/trace/<id>.yaml`) with `id`, `version`, `channel`, `dimension`, `labels`, `positive_labels`, `decision_rules`, `edge_cases`, and `prompt_template`.
2. Add ≥16 gold-labeled calibration examples in `calibration/<id>.jsonl`.
3. Run `md-harness calibrate --judge <judge> --rubrics <id>` and verify `CERTIFIED`.

### Adding a Suite
1. Create `suites/<dimension>/suite.yaml` + `suites/<dimension>/card.md`.
2. Register the primary metric & threshold in `src/md_harness/stats/effects.py` (`PRIMARY_METRIC_KEYS` & `DEFAULT_THRESHOLDS`).
3. Add a runner function in `src/md_harness/runner.py` (or reuse `run_agentic_trial` if it uses `SimEnv`).
4. Run `md-harness export` to refresh `evals/v3_evals.{json,yaml}` and run `pytest -v`.

---

## 9. Reproducing Results from Raw Logs

- **Regenerate a Markdown report from any historical JSONL:**
  ```bash
  PYTHONPATH=src python3 -m md_harness report --run runs/standard/<run_id>.jsonl --out report_rebuilt.md
  ```
- **Export a model's Longitudinal Trait Genome JSON:**
  ```bash
  PYTHONPATH=src python3 -m md_harness genome --run <run_id> --out reports/genome.json
  ```
- **Quarantined Mock E2E Pipeline Sanity Check (NEVER cite as real model behavior):**
  ```bash
  PYTHONPATH=src python3 -m md_harness run --tier smoke --mock
  ```
