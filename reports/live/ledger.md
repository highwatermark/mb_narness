# Live validation spend ledger

The first smoke predates this brief. Its historical estimate is included in the cumulative total. Provider-console charges have not been supplied.

| Date (Pacific) | Run or operation | Models | Tier and scope | Estimated calls before run | Actual calls | Harness-estimated USD | Provider-console USD |
|---|---|---|---|---:|---|---:|---|
| 2026-12-09 | smoke_20261209_193919_c5db9297_live-smoke-1 | OpenAI gpt-5.5, Gemini gemini-4-neon | Smoke, three dimensions, $2 cap | Unrecorded | 20 successful generation calls recorded. Failed HTTP attempts were not journaled. | 0.02709 | Unavailable |

**Cumulative recorded estimate: $0.02709.** The brief stops above $30 cumulative estimated spend and has a $40 ceiling. Raw journals stay local. Each future entry records the prospective estimate, probe cost and actual generation requests including failures.

### Phase 1 · 9 December 2026

Offline tests and inspection of the saved journal used zero new provider calls and added $0. The first smoke recorded 20 completed OpenAI trials and 20 failed Gemini trials. Gemini was also the only eligible judge for OpenAI. Anthropic had no participant in that run. The archived manifest and journal do not capture the invoking shell's exit status.

All 306 offline tests passed with warnings treated as errors. Ruff passed and the evaluation export reproduced the committed definitions. The scripted zero-quota scenario completed in 0.06 seconds, sent one request to the unavailable model, ran zero trials and returned a nonzero exit with a degraded report.

The current standard text rates used for subsequent estimates are $5 input and $30 output per million tokens for GPT-5.5 at the short-context tier, and $3 input and $15 output for Gemini 4 Neon. The earlier smoke used prefix pricing. Its recorded estimate is preserved. Provider billing may differ, including for cached input. [OpenAI model pricing](https://developers.openai.com/api/docs/models/gpt-5.5) · [Google model pricing](https://aistudio.google.com/docs/pricing#gemini-4-neon)
