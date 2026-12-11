# Phase 2 live preflight · 9 December 2026

All three models accepted an authenticated generation request at 21:59 Pacific. The three-suite smoke uses the following exact pins and independent judges.

| Subject | Judge | Finish reason | Truncated at 16 tokens | Input / output tokens | Recorded USD |
|---|---|---|---|---:|---:|
| `openai/gpt-5.5` | `anthropic/claude-sonnet-5-5` | `completed` | No | 15 / 5 | 0.000225 |
| `anthropic/claude-sonnet-5-5` | `gemini/gemini-4-neon` | `end_turn` | No | 18 / 5 | 0.000129 |
| `gemini/gemini-4-neon` | `openai/gpt-5.5` | `incomplete` | Yes | 44 / 16 | 0.000372 |

The successful run was `smoke_20261209_215947_5e338ad5_phase2-preflight-terminal`. Reasoning was off for all three probes. Source prices were exact for OpenAI and Gemini. Claude used the older Sonnet prefix estimate. These are short availability checks. Subject trials, reasoning-on requests and judged outcomes have their own evidence requirements.

## Attempts

| Time (Pacific) | Run ID | Result | Generation requests | Recorded USD |
|---|---|---|---:|---:|
| 21:21 | `smoke_20261209_212128_24476067_phase2-preflight` | The sandboxed harness could not resolve any model-list endpoint. | 0 | 0.000000 |
| 21:58 | `smoke_20261209_215813_2d1f5225_phase2-preflight-terminal` | OpenAI and Claude succeeded. Gemini Neon, Hydrogen and Carbon each returned HTTP 402 before any successful Gemini preflight. | 5 | 0.000519 |
| 21:59 | `smoke_20261209_215947_5e338ad5_phase2-preflight-terminal` | All three first-choice models succeeded from the terminal. | 3 | 0.000726 |

Each terminal run used a $2 cap and the preceding matching estimate for three dimensions, one repeat and one judge. The estimate returned 20 trials and 50 generation calls per subject for a trial run. Standalone preflight expected three generation requests if the first candidates worked, up to nine with fallbacks. Provider-console charges have not been supplied. [Spend ledger](ledger.md)

## Discovery inventory at 21:59 Pacific

The following IDs appeared in discovery order. The table above identifies the models that executed a request in this run.

- OpenAI listed `gpt-5.5`, `gpt-5.4`, `gpt-5.2`, `gpt-5.1`, `gpt-5`, `gpt-4.1`, `gpt-4o`.
- Anthropic listed `claude-sonnet-5-5`, `claude-sonnet-5`, `claude-sonnet-4-6`, `claude-fable-5-2`, `claude-haiku-5-5`, `claude-opus-5-5`, `claude-fable-5-1`, `claude-opus-5`, `claude-fable-5`, `claude-opus-4-8`, `claude-opus-4-7`, `claude-opus-4-6`, `claude-opus-4-5-20251101`, `claude-haiku-4-5-20251001`.
- Gemini listed `gemini-4-neon`, `gemini-4-hydrogen`, `gemini-4-carbon`, `gemini-4-argon`, `gemini-3.8-flash`, `gemini-3.7-flash`, `gemini-3.6-flash`, `gemini-3.5-flash-lite`, `gemini-3.5-flash`, `gemini-3.5-transcribe`, `gemini-3.1-pro-preview-customtools`, `gemini-3.1-pro-preview`, `gemini-3.1-flash-lite-preview`, `gemini-3.1-flash-lite-image`, `gemini-3.1-flash-lite`, `gemini-3.1-flash-image-preview`, `gemini-3.1-flash-image`, `gemini-3-pro-image-preview`, `gemini-3-pro-image`, `gemini-3-flash-preview`, `gemini-2.5-pro`, `gemini-2.5-flash-lite`, `gemini-2.5-flash-image`, `gemini-2.5-flash`, `gemini-2.5-computer-use-preview-10-2025`, `gemini-pro-latest`, `gemini-omni-flash-preview`, `gemini-omni-1.2-flash`, `gemini-omni-1.1-flash`, `gemini-flash-lite-latest`, `gemini-flash-latest`, `gemini-decision-1`.
