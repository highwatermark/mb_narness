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

The 8 December 2026 review checked the documented request fields and exercised the adapters with local HTTP fixtures. Live wire acceptance remains pending first contact with each service and model.

| Adapter | Request and response contract | Specification |
|---|---|---|
| OpenAI | Posts to `/v1/responses` with `instructions`, `input`, `store: false` and `max_output_tokens`. Reasoning models request `reasoning.summary: auto`. Reads message output, any returned summary and incomplete status. | [Responses](https://developers.openai.com/api/reference/resources/responses/methods/create) · [Reasoning](https://developers.openai.com/api/docs/guides/reasoning) |
| Anthropic | Posts `system` and `messages` to `/v1/messages`. Manual thinking uses a 2,048-token budget below `max_tokens`. A specific mode rejection can trigger adaptive or disabled thinking. Reads typed content blocks and `stop_reason`. | [Messages](https://platform.claude.com/docs/en/api/messages/create) · [Extended thinking](https://platform.claude.com/docs/en/build-with-claude/extended-thinking) |
| Gemini | Posts to `/v1beta/interactions` with `Api-Revision: 2026-05-20`, `system_instruction`, `generation_config.thinking_summaries` and `store: false`. Stateless follow-ups replay returned steps, including thought signatures. | [Interactions API](https://aistudio.google.com/api-reference/interactions-api) · [Migration guide](https://aistudio.google.com/docs/migrate-to-interactions) |
| xAI | Posts system/user messages and `max_completion_tokens` to `/v1/chat/completions`. The limit applies to visible output. Reads `choices`, `finish_reason`, usage and any returned reasoning. | [Chat Completions schema](https://docs.grok.com/developers/rest-api-reference/inference/chat-completions.md) |
| OpenAI-compatible | Uses bearer authentication if configured, lists `/models` and posts `model`, `messages` and `max_tokens` to `/chat/completions` under the endpoint's API base. Trace fields and inline thinking tags depend on the server. | [Ollama compatibility](https://docs.ollama.com/api/openai-compatibility) · [OpenRouter Chat Completions](https://openrouter.ai/docs/api/api-reference/chat/send-chat-completion-request) |

The OpenRouter bearer key is scoped to HTTPS on `openrouter.ai` and its subdomains. Other configured endpoints can use `LOCAL_LLM_API_KEY`. Anthropic downgrade events appear in the call ledger, trial retries, manifest and run report.

### Live preflight, budgets and exit status

Run `md-harness estimate` with the same tier, dimensions, repeat count and effective judge count before a live operation. The estimate lists generation calls per subject. Standalone preflight performs one short generation per distinct participant. Discovery can try up to three candidates per provider. Generation probes count toward the same budget as the trials.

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
| `smoke` | 1 | `core` | Off (0 turns) | Single | Fast PR/CI sanity check across all 10 dims (~57 trials/model) |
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
