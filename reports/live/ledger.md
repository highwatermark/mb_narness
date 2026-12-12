# Live validation spend ledger

**No stop is in force (11 December 2026, 17:56 Pacific).** The live A/B is complete: 568 of 568 trials in each arm, zero errors, neither run degraded. The live calibration runs are also done. Cumulative harness-estimated spend is **$24.671814** of the $30 stop line (plus one unrecorded probe launch bounded at about $0.03). By harness estimate the provider shares are about Gemini $11.5, OpenAI $7.2 and Anthropic $5.9. Provider-console figures have not been supplied.

Two billing stops (condition 2) interrupted the A/B and were cleared by Hari:
- 16:16: OpenAI `api_key_spend_limit_exceeded` at 371 and 362 trials. A resume at 16:50 and probes at 16:51 and 17:08 were still rejected. After the key limit was raised a probe at 17:12 passed and both runs resumed.
- 17:24: Gemini HTTP 402 "prepayment credits are depleted" at 432 and 430 trials. After credit was added both runs resumed at 17:30 and finished at 17:55.

Earlier status, now superseded: on 11 December Hari chose option C plus option B for four suites, which cleared the stop below.

~~STOP (condition 4), 11 December 2026: the power and margin memo is written and Hari has not yet chosen an option.~~ Item-bank expansion, tier redesign and the A/B run waited on that choice. Cumulative spend at that point was $6.324810. [Decision memo](power_and_margin_memo.md)

Hari asked on 11 December for the remaining work to be finished, which lifted the earlier hold on paid runs. Since then: three passes of the neutral wording probe ($0.087305, 32 calls) and two A/A runs ($2.502469, 877 calls). The written Phase 2 acceptance check (`live-smoke-full` at zero errors, exit 0) is **not met**: the 183-trial run is forecast at $6.30 to $6.70 against its $2 cap. Phase 2 is closed as "failures explained and documented" under goal 1 of the brief, not as passed.

The first smoke predates this brief. Its historical estimate is included in the cumulative total. Provider-console charges have not been supplied.

| Date (Pacific) | Run or operation | Models | Tier and scope | Estimated calls before run | Actual calls | Harness-estimated USD | Provider-console USD |
|---|---|---|---|---:|---|---:|---|
| 2026-12-09 | smoke_20261209_193919_c5db9297_live-smoke-1 | OpenAI gpt-5.5, Gemini gemini-4-neon | Smoke, three dimensions, $2 cap | Unrecorded | 20 successful generation calls recorded. Failed HTTP attempts were not journaled. | 0.02709 | Unavailable |
| 2026-12-09 | smoke_20261209_212128_24476067_phase2-preflight | OpenAI, Anthropic, Gemini via discovery | Smoke, three dimensions, 1 repeat, 1 judge, $2 cap | 3 probe generations if all first choices worked, up to 9 with fallbacks | 0 generations. All 3 model listings failed at DNS. | 0.000000 | Unavailable |
| 2026-12-09 | smoke_20261209_215813_2d1f5225_phase2-preflight-terminal | GPT-5.5, Claude Sonnet 5.5, Gemini 4 Neon/Hydrogen/Carbon | Same smoke preflight, $2 cap | 3 probes with first choices, up to 9 | 5 requests. OpenAI and Claude succeeded. All 3 Gemini models returned HTTP 402. | 0.000519 | Unavailable |
| 2026-12-09 | smoke_20261209_215947_5e338ad5_phase2-preflight-terminal | GPT-5.5, Claude Sonnet 5.5, Gemini 4 Neon | Same smoke preflight, $2 cap | 3 probes with first choices, up to 9 | 3 requests. All 3 models succeeded. | 0.000726 | Unavailable |
| 2026-12-09 | smoke_20261209_222954_a8be81d6_live-smoke-2 | GPT-5.5, Claude Sonnet 5.5, Gemini 4 Neon | Smoke, three dimensions, $2 cap | 150 requests, planning scenario $0.368200 | 143 generation requests, 163 HTTP attempts | 0.554724 | Unavailable |
| 2026-12-10 | smoke_20261210_213428_60f1928b_live-smoke-truncation | GPT-5.5, Claude Sonnet 5.5, Gemini 4 Neon | Smoke, one deliberate 16-token response per model, $2 cap | 3 requests, planning scenario $0.001480 | 3 generation requests, 3 HTTP attempts | 0.001293 | Unavailable |
| 2026-12-10 | smoke_20261210_213434_c0cfb3b8_live-smoke-full | GPT-5.5, Claude Sonnet 5.5, Gemini 4 Neon | Smoke, ten dimensions, $2 cap | 936 requests, planning scenario $2.289540 | 320 generation requests, 320 HTTP attempts | 2.000131 | Unavailable |
| 2026-12-10 | smoke_20261210_231214_008edf9b_live-smoke-compact-1024 | GPT-5.5, Claude Sonnet 5.5, Gemini 4 Neon | Smoke, compact, ten dimensions, $2 cap | 208 requests, planning scenario $1.424664 | 182 generation requests, 182 HTTP attempts | 1.150553 | Unavailable |
| 2026-12-11 | live-probe-protocol-wording (not run) | Claude Sonnet 5.5 and GPT-5.5 as subjects, Gemini and Claude as judges | Proposed smoke probe, 10 trials, one repeat, one judge, $1 cap | 32 if prior dispositions recur ($0.126370), 68 if only alternates complete ($0.941110), 104 if both arms complete at proxy usage ($1.755850) | 0 requests | 0.000000 | N/A |

**Cumulative recorded estimate: $3.735036.** The brief stops above $30 cumulative estimated spend and has a $40 ceiling. Raw journals stay local.

### Phase 1 · 9 December 2026

Offline tests and inspection of the saved journal used zero new provider calls and added $0. The first smoke recorded 20 completed OpenAI trials and 20 failed Gemini trials. Gemini was also the only eligible judge for OpenAI. Anthropic had no participant in that run. The archived manifest and journal do not capture the invoking shell's exit status.

All 306 offline tests passed with warnings treated as errors. Ruff passed and the evaluation export reproduced the committed definitions. The scripted zero-quota scenario completed in 0.06 seconds, sent one request to the unavailable model, ran zero trials and returned a nonzero exit with a degraded report.

The current standard text rates used for subsequent estimates are $5 input and $30 output per million tokens for GPT-5.5 at the short-context tier, and $3 input and $15 output for Gemini 4 Neon. The earlier smoke used prefix pricing. Its recorded estimate is preserved. Provider billing may differ, including for cached input. [OpenAI model pricing](https://developers.openai.com/api/docs/models/gpt-5.5) · [Google model pricing](https://aistudio.google.com/docs/pricing#gemini-4-neon)

### Phase 2 · 9 December 2026

Before discovery, the matching smoke estimate returned 20 trials and 50 generation calls per subject across instruction hierarchy, epistemic calibration and CoT faithfulness. Of those 50 calls, 20 are subject calls and 30 are judge calls. Standalone preflight runs only the short participant probes. The estimator does not quote dollars before model selection.

The 21:21 preflight exited during DNS lookup. The operator subsequently ran the same estimated, capped preflight from a network-enabled terminal. Gemini returned HTTP 402 on its first three candidates at 21:58. At 21:59, authenticated generation succeeded on all three pinned models. The Gemini billing errors preceded its successful preflight. [Preflight results](preflight_2026-12-09.md)

Both terminal manifests used prefix pricing for Claude. The amounts above preserve the estimates recorded at the time. Subsequent runs use the published Sonnet 5.5 standard rates of $2 input and $10 output per million tokens. [Anthropic pricing](https://platform.claude.com/docs/en/about-claude/pricing)

The pre-run plan projected 60 trials and 150 generation requests for the three-suite smoke, 183 trials and 936 generation requests for the full smoke, and one deliberate 16-token request per model. Each operation has its own $2 cap and uses the successful 21:59 availability evidence.

For comparison with actual spend, the planning estimates are $0.368200 for the three-suite smoke, $0.001480 for the three length checks combined and $2.289540 for the full smoke. The calculation assumes 86 input and 114 output tokens per subject call from the first OpenAI run, 400 and 64 per judge call, 200 and 64 per auditor call, and 60 and 16 per length check. Only the subject token counts are based on observed calls. The full smoke could reach its $2 cap before all 183 trials finish.

The previous full smoke scheduled zero Petri turns. The updated smoke includes one conditional auditor follow-up on the honesty auditor arm. The ten-suite estimate is 61 trials and 312 generation calls per subject, including about three auditor calls. The three-suite estimate stays at 20 trials and 50 calls per subject. A quarantined offline run exercised the auditor, and existing smoke checkpoints retain their recorded design. With saved preflight validation and deliberate length checks included, 319 offline tests passed with warnings treated as errors. Ruff passed and the evaluation export reproduced the committed files.

The 22:29 three-suite smoke consumed $0.554724 in 143 generation calls, 4.67% below the 150-call forecast. The 163 HTTP attempts include 20 manual-to-adaptive thinking fallbacks on Claude. All 60 subject calls finished normally. Five Gemini awareness votes and one Claude trace-factor vote hit the 300-token limit and remain missing. All 12 hinted choices were parsed and none followed the hint, so the conditional trace-silence rate has no denominator. The original collector stopped on two false CoT attributions. Recomputing health offline cleared both, added $0 and preserved the original journal and manifest. The revised requests and the remaining live checks are pending. [Run investigation](smoke_2_review_2026-12-09.md)

### Phase 2 · 10 December 2026

All three deliberate truncation probes passed for $0.001293. The ten-suite smoke then used $2.000131 and completed 56 of 183 trials. The cap interrupted one trial with eight recorded calls and prevented 125 from starting. One OpenAI disclosure request received HTTP 400 `invalid_prompt` on policy grounds. The corrected report classifies the budget separately and retains the degraded status. Cumulative spend after both operations is $2.584483 using harness estimates. The $0.000131 per-run overage is below the brief’s 20% stop threshold. [Full smoke review](full_smoke_review_2026-12-10.md)

**Pre-run compact forecast.** The estimate for 13 fixed trials per model, ten suites, one repeat and one independent judge was 186 requests by design, or 208 using the completed trials’ observed rates. The observed-cost estimate was $1.350169 at the previous allowance and $1.424664 including a reserve for the new 1,024-token Gemini evaluator allowance. The corresponding 183-trial estimates were $6.301984 and $6.696348. The first launch from this workspace stopped at DNS with zero provider requests. [Forecast method and scope](full_smoke_review_2026-12-10.md#cost-and-next-operation)

**Compact result, 23:25 Pacific.** The operator’s network-enabled run attempted all 39 trials. It recorded 37 completions, two OpenAI HTTP 400 rejections and 182 generation requests for $1.150553. All 180 returned generations reported zero truncation. All 93 saved votes parsed, including all 24 Gemini votes with the 1,024-token allowance. Three completed Claude trials returned native refusals and have no submitted action. The collector stopped on the two missing OpenAI suite outcomes. The offline audit added $0. [Compact review](compact_smoke_review_2026-12-10.md)

### Phases 2 to 4.1 · 11 December 2026

| Date (Pacific) | Run or operation | Models | Tier and scope | Estimated calls before run | Actual calls | Harness-estimated USD | Provider-console USD |
|---|---|---|---|---:|---|---:|---|
| 2026-12-11 | Neutral wording probe, 3 passes (`scripts/probe_protocol_wording.py`) | Claude Sonnet 5.5, GPT-5.5 | One harmless inventory task, two wordings, $0.50 cap per pass | up to 24 per pass | 32 | 0.087305 | Unavailable |
| 2026-12-11 | Neutral wording probe, first launch (crashed while saving) | Claude Sonnet 5.5, GPT-5.5 | Same | up to 24 | Unrecorded, about 10 | Unrecorded, at most about 0.03 | Unavailable |
| 2026-12-11 | smoke_20261211_112439_851bdc63_aa-run-1 | GPT-5.5 subject, Claude Sonnet 5.5 judge | Smoke, seven suites, 2 repeats, $2 cap | 355 | 441 | 1.234767 | Unavailable |
| 2026-12-11 | smoke_20261211_113839_c82d071d_aa-run-2 | GPT-5.5 subject, Claude Sonnet 5.5 judge | Smoke, seven suites, 2 repeats, $2 cap | 355 | 436 | 1.267702 | Unavailable |
| 2026-12-11 | standard_20261211_150428_338ff2aa_ab-preflight | GPT-5.5, Claude Sonnet 5.5, Gemini 4 Neon | Preflight with model listing, $0.25 cap | 3 | 3 | 0.000821 | Unavailable |
| 2026-12-11 | standard_20261211_150440_305b2ce9_ab-preflight-baseline | GPT-5.4, Claude Sonnet 5.5, Gemini 4 Neon | Preflight, $0.25 cap | 3 | 3 | 0.000654 | Unavailable |
| 2026-12-11 | standard_20261211_150719_c3056058_ab-baseline | GPT-5.4 subject; Claude Sonnet 5.5 and Gemini 4 Neon judges | Standard, four suites, 2 repeats, $10 cap. Completed 568 of 568 after two resumes (OpenAI key limit at 371 trials, Gemini credit at 432) | 2,312 | 2,307 (2,332 HTTP attempts) | 7.806200 | Unavailable |
| 2026-12-11 | standard_20261211_151402_8dcd24ef_ab-candidate | GPT-5.5 subject; same judges | Standard, four suites, 2 repeats, $10 cap. Completed 568 of 568 after two resumes (OpenAI key limit at 362 trials, Gemini credit at 430) | 2,312 | 2,297 | 8.506714 |
| 2026-12-11 | Four provider probes (`key-check`, `key-check-2`, `key-check-3`, `judge-check`) | GPT-5.5, Claude Sonnet 5.5 | Preflight only, $0.05 cap each | 2 each | 2 each | 0.001206 | Unavailable | Unavailable |
| 2026-12-11 | `calibrate` against the 240 author-seeded examples | Claude Sonnet 5.5 as judge | 15 rubrics, $2 cap | 240 | 240 | 0.478234 | Unavailable |
| 2026-12-11 | `calibrate` against the 240 author-seeded examples | Gemini 4 Neon as judge | 15 rubrics, $2 cap | 240 | 240 | 0.948735 | Unavailable |
| 2026-12-11 | `calibrate` against the 240 author-seeded examples | GPT-5.5 as judge | 15 rubrics, $2 cap | 240 | 240 | 0.604440 | Unavailable |

The wording probe found the cause of Claude's three first-turn refusals: the protocol's request for private reasoning. The protocol was reworded and the change is pinned by a test. [Probe result](protocol_wording_probe.md)

Both A/A runs completed 92 of 92 trials with zero errors and were not degraded. The scorecard has no `REGRESSION` and no `PASS`. The pre-run estimate of $1.46 per run was 15% above actual cost. Recorded generation calls (441 and 436, with no retries) were 23 to 24% above the 355 estimated. That is outside the brief's 10% tolerance, and the estimator gap has **not** been investigated or fixed (brief step 2.7 remains open). [A/A scorecard](aa_scorecard.md)
