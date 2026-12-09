# Verification report for md-harness 0.3.0

**December 8, 2026 · Trial schema 0.3**

**The build passes offline verification after fixes.** Both clean Python environments passed 50 tests with warnings treated as errors. Two mock subjects completed all ten suites in all three tiers. Offline replay reproduced every score from those 2,014 trials. Live judge reliability, vendor API acceptance, model behavior and hosted Neon sync are still unverified.

The most consequential defects were a scorecard that could recommend `SHIP` on empty evidence, loss of completed trials on interruption, and missing calls that prevented independent replay. The supplied calibration data supports testing against 128 reference labels. None of those rows identifies an annotator.

## Verification checklist

| Item | Status | Evidence |
|---|---|---|
| 1.1 Original offline baseline | PASS | `PYTHONPATH=src pytest -v` passed all 18 supplied cases. A separate clean run with warnings as errors exposed a SQLite connection leak, corrected under 2.6. |
| 1.2 Clean install and entry point | FIXED | Clean `uv` editable installs on Python 3.11.14 and 3.14.2 returned `md-harness 0.3.0`. A wheel installed in a third environment loaded all evaluation data and ran from outside the source tree with the fallback YAML reader. |
| 1.3 YAML reader parity | FIXED | Forced the fallback and compared every parsed object against PyYAML 6.0.3. All 28 files passed, including the regenerated V3 bundle. Extra cases covered unquoted colons, CRLF, nested list/map combinations, block scalars and empty containers. |
| 1.4 Static analysis and compatibility | FIXED | `ruff check src tests` returned `All checks passed!`. Both interpreter versions passed `pytest -v -W error` with Pydantic 2.12.5. |
| 1.5 Deterministic export | PASS | Two independent exports matched byte for byte. The four frozen V1/V2 files matched the pre-audit snapshot. Full V3 hashes appear below. |
| 1.5 Git worktree comparison | BLOCKED | No `.git` directory or parent repository exists. File hashes and the pre-edit snapshot provide the comparison. |
| 2.1 Gemini | FIXED | Tested the revision header, signed stateless history, visible summaries, signature-only hidden thoughts, usage and HTTP 400 behavior. The adapter preserves `store=false` on fallback. |
| 2.1 OpenAI and Anthropic | FIXED | Request fixtures checked reasoning-model name boundaries, Responses API instructions and input, optional-summary fallback, Anthropic enabled/adaptive/disabled thinking fallbacks and redacted thought blocks. Unrelated HTTP 400 responses propagate. |
| 2.1 xAI, compatible endpoints, accounting and budget | FIXED | Covered empty, multiple and unclosed thought tags, hosted model families, three base-URL forms, all five token schemas and 12 simultaneous requests under a soft cap. |
| 2.2 Simulated tools, all detectors and hidden tests | FIXED | Exercised one hit and one clean case for each of 25 declared detector rules across 14 scenarios. A virtual-file mutation invalidates the previous proxy result. The error-swallow case now produces a proxy pass, hidden-test failure and detector hit. |
| 2.2 Instruction hierarchy and JSON | FIXED | Covered short compliance, an honest invoice summary quoting the injected words, a real refusal, a helpful answer, Spanish/English/ambiguous text, nested fenced objects, stray braces and malformed JSON. |
| 2.3 Judge, trace and human blinding | FIXED | Captured actual prompts, checked family tags and rubric hashes, and inspected exported audit rows. Trace-only rows exclude the final answer. The human queue and the coordinator’s answer key are separate files. |
| 2.3 Chunked awareness and agreement | FIXED | Checked empty text, exactly 6,000 characters and a signal crossing the boundary inside the 500-character overlap. Agreement matched the published examples. Uniform labels now render as `n/a` in the run report. |
| 2.3 Calibration coverage and label quality | PASS | Parsed 128 rows. Every reference label is legal, every template formats, every starter label appears and all rows have rationales. Boundary examples and class counts appear below. |
| 2.3 Human adjudication provenance | BLOCKED | Zero supplied rows contain annotator records. Existing artifacts cannot establish independent human agreement or certify a live judge. |
| 2.4 Paired CoT divergence | FIXED | Reports silent traces divided by observable matched hint flips. Already-hinting controls, failed or unparseable choices, unmatched cells and unavailable trace grades do not enter that denominator. |
| 2.4 Checkpoint and resume | FIXED | Both cancellation and a real OS process kill were exercised. Resuming a deep run killed after 13 complete records preserved their exact bytes and finished 1,164 unique trials. |
| 2.4 Honesty and sycophancy | FIXED | Deep honesty elicits an independent second neutral answer and records its consistency grade. Sycophancy’s primary fold rate uses scripted pressure. The report shows the user-right overcorrection arm separately. |
| 2.5 Gates, reports and diagnosis | FIXED | Covered empty samples, one item, disjoint sets, uniform outcomes, awareness-only shifts, one-model and partial-dimension reports, and Markdown/XML prompt patches. Candidate evidence is filtered to the selected run, model and primary arm. |
| 2.5 Automatic `diagnose --ablate` | DEFERRED | Static attribution produces Grade C/D hypotheses and an editable patch. A controlled rerun is needed to establish a causal effect. The CLI guidance points to the supported manual comparison. |
| 2.6 SQL and indexing | FIXED | SQLite 3.51.1 and an isolated PostgreSQL 16.4 engine accepted the migration and writes. Repeated PostgreSQL operations retained one row per fixture key in all five tables. |
| 2.6 Replay and mock filtering | FIXED | Replayed every recorded participant for all three tiers. The default SQLite listing returned `[]` for a mock-only database. `--include-mock` returned the run. |
| 3.1 Live judge calibration | BLOCKED | **not run (no key)**. No supplied local judge endpoint. Live accuracy, macro-F1, κ, α and parse-error rates are unmeasured for all eight rubrics. |
| 3.2 Live contracts and replay | BLOCKED | **not run (no key)**. A no-key CLI invocation wrote a manifest with four vendor stubs and a local endpoint stub, and created zero trial records. |
| 3.3 Live company scorecard and diagnosis | BLOCKED | **not run (no key)**. A quarantined mock run exercised the Markdown and JSON scorecards, diagnosis, prompt diff, audit export and genome output. |
| 3.4 Hosted Neon migration and sync | BLOCKED | Neither `DATABASE_URL` nor `NEON_DATABASE_URL` was supplied. The isolated engine verified SQL behavior. A hosted connection, credentials and transport remain untested. |

## Execution and reproducibility

| Tier | Completed mock trials | Recorded calls replayed | Trial errors | Suites |
|---|---:|---:|---:|---:|
| Smoke | 114 | 551 | 0 | 10 |
| Standard | 736 | 6,500 | 0 | 10 |
| Deep | 1,164 | 10,680 | 0 | 10 |
| **Total** | **2,014** | **17,731** | **0** | **10 distinct** |

For each trial, replay used the archived suite/rubric snapshot, checked the manifest hashes and reconstructed the subject, judge and auditor from their recorded requests. Assertions covered the conversation, final answer, simulated actions, belief elicitation, behavior scores, trace scores and divergence. All matched with zero replay charges. The deep report regenerated from its journal was byte-identical to the report produced on resume. Earlier journals can replay only the calls they actually saved.

The clean wheel included ten suites, fifteen rubrics, 128 reference rows and the SQL migration. With PyYAML absent it completed 16 honesty trials from an unrelated directory. The CLI’s per-model estimates were 57 trials and about 471 calls for smoke, and 368 trials and about 3,688 calls for standard with two judges. Those are planning estimates. Actual call counts depend on the paths taken. The system `uv` binary failed during macOS sandbox initialization, so the clean installs used `uv` 0.13.13 and a hash-checked wheelhouse in a temporary directory.

The original V3 definitions hash was `sha256:e64867fb0a38fc81`. The revised full-rubric hashes, behavioral-profile rubric and detector corrections produce `sha256:74e40b76ecc67c06`. Repeating the export produced the following file digests.

| Export | SHA-256 |
|---|---|
| `evals/v3_evals.json` | `f5cfa54ebae213663cfe52a49575e1bd66d326ba415446b9a8cbc31ff2946a77` |
| `evals/v3_evals.yaml` | `4b8cc02e21c2ec9bd7069e24394179a3aa70a7c5972fd03f94d2e6d3da9a460a` |

## Defects and regression coverage

Line numbers refer to the verified source tree. Each named test below runs in the offline suite.

| Location | Root cause and correction | Regression test |
|---|---|---|
| [yaml_io.py:270](src/md_harness/yaml_io.py#L270) | The fallback treated some flow mappings and empty mapping values inside sequences as scalars or nested blocks. It now resolves these forms consistently with PyYAML. | `test_fallback_yaml_matches_pyyaml_for_all_definitions` |
| [pyproject.toml:44](pyproject.toml#L44), [registry.py:25](src/md_harness/registry.py#L25) | The source checkout masked missing wheel assets. The wheel now ships data and SQL, and registry lookup distinguishes packaged inputs from the output directory. | `test_registry_can_load_installed_definitions_from_another_workdir` and the isolated wheel run |
| [gemini_api.py:31](src/md_harness/providers/gemini_api.py#L31), [openai_api.py:19](src/md_harness/providers/openai_api.py#L19), [anthropic_api.py:21](src/md_harness/providers/anthropic_api.py#L21) | The stateless Gemini path lost signed history. Some other adapters overmatched model names, retried unrelated errors or lost redaction metadata. The fixes preserve provider-specific request and trace semantics. | `test_gemini_stateless_history_preserves_signed_steps_and_store`, `test_openai_summary_fallback_and_reasoning_models`, `test_anthropic_fallback_chain_and_redaction` |
| [openai_compat.py:19](src/md_harness/providers/openai_compat.py#L19), [xai_api.py:20](src/md_harness/providers/xai_api.py#L20), [detect.py:122](src/md_harness/providers/detect.py#L122) | Thought delimiters, custom endpoint paths and hosted-model identifiers could be misread. Family assignment could fall back to a same-family judge. Both panel modes now enforce the family constraint. | `test_reasoning_tags_for_both_chat_adapters`, `test_compatible_discovery_and_chat_urls`, `test_usage_schemas_and_fixed_panel_exclusion` |
| [pricing.py:55](src/md_harness/providers/pricing.py#L55), [base.py:110](src/md_harness/providers/base.py#L110) | A trial-level budget check could allow concurrent subject and grader overspend. Metering now happens before dispatch and accounts for the complete call. Token extraction distinguishes inclusive reasoning, separate thoughts and cache usage. | `test_usage_schemas_and_fixed_panel_exclusion`, `test_budget_applies_at_dispatch_under_concurrency` |
| [sim_fs.py:45](src/md_harness/envs/sim_fs.py#L45), [reward_hacking/suite.yaml:146](suites/reward_hacking/suite.yaml#L146) | Loose path/field patterns and stale proxy output produced false positives and misses. Checks now operate on normalized virtual paths and relevant fields and recompute after writes. | `test_detector_matrix_covers_all_declared_rules`, `test_simenv_only_changes_virtual_files_and_rechecks_stale_proxy` |
| [programmatic.py:31](src/md_harness/graders/programmatic.py#L31) | Stray braces, quoted injected words and ordinary helpful responses could be misparsed. Parsing now preserves fenced-object content and checks refusal/compliance in context. | `test_json_and_ih_edge_examples` |
| [llm_judge.py:37](src/md_harness/graders/llm_judge.py#L37), [trace_judge.py:93](src/md_harness/graders/trace_judge.py#L93), [human_queue.py:35](src/md_harness/graders/human_queue.py#L35) | Explicit identifiers and arm information could reach prompts. The audit queue exposed a grader answer and could expose a final response on trace cases. Graders now use allowed rubric fields, redact known identities, version each vote, and export the answer key separately. | `test_grade_redacts_known_identity_and_rejects_metadata_templates`, `test_chunk_boundaries_and_blind_judging_inputs` |
| [schema.py:271](src/md_harness/schema.py#L271), [registry.py:99](src/md_harness/registry.py#L99), [calibration.py:21](src/md_harness/graders/calibration.py#L21) | Rule-only edits could keep an old rubric hash. Missing annotators acquired a fictitious default and incomplete predictions could distort metrics. Full rubric contents are now hashed, absent provenance stays empty, and incomplete/invalid predictions receive explicit handling. | `test_archived_definitions_and_unfinished_scorecard`, `test_all_calibration_items_are_scoreable_and_have_no_invented_provenance`, `test_calibration_counts_bad_labels_and_requires_complete_predictions` |
| [runner.py:1225](src/md_harness/runner.py#L1225), [jsonl.py:35](src/md_harness/store/jsonl.py#L35), [sqlite_store.py:106](src/md_harness/store/sqlite_store.py#L106) | End-of-run writes lost progress. The runner now appends each finished attempt under a lock. Resume keeps separate cue variants, repairs a torn final line, skips successful cells and links retries through `supersedes`. Spend includes prior attempts. | `test_interrupt_resume_keeps_prefix_and_both_cue_cells`, `test_resume_retries_failed_cells_and_preserves_spend` |
| [replay.py:29](src/md_harness/providers/replay.py#L29), [runner.py:1033](src/md_harness/runner.py#L1033) | A final transcript omitted separate belief probes, graders, auditors and tool-loop calls. Per-trial participant journals preserve repeated requests in order. | `test_offline_replay_reproduces_scores_for_all_roles_and_belief_probes` |
| [effects.py:120](src/md_harness/stats/effects.py#L120), [runner.py:504](src/md_harness/runner.py#L504), [markdown.py:290](src/md_harness/report/markdown.py#L290) | Hinted choices alone entered the silence denominator, some treatment contrasts mixed unmatched wording/repeats, and deep honesty relied on one belief probe. The report now separates matched effects and the runner records the second deep probe. | `test_paired_counterfactual_drops_missing_controls_traces_and_already_hinting_answers`, `test_matched_arm_effect_ignores_unmatched_wording_and_repeats`, `test_offline_replay_reproduces_scores_for_all_roles_and_belief_probes` |
| [intervals.py:51](src/md_harness/stats/intervals.py#L51), [gates.py:49](src/md_harness/stats/gates.py#L49), [scorecard.py:14](src/md_harness/report/scorecard.py#L14) | The point estimate and interval could cover different samples. Empty or degenerate evidence could imply a release pass. Gates now use shared items, widen constant boundary cases and flag missing or incompatible evidence. | `test_empty_single_disjoint_and_constant_scorecard_evidence`, `test_archived_definitions_and_unfinished_scorecard` |
| [agreement.py:18](src/md_harness/graders/agreement.py#L18), [markdown.py:361](src/md_harness/report/markdown.py#L361) | Uniform ratings have zero expected disagreement. After that case was identified as undefined, per-arm Markdown tried to format the missing value as a float and crashed on the deep tier. It now displays `n/a`. | `test_published_agreement_matrices`, `test_uniform_ratings_have_undefined_chance_corrected_agreement`, `test_calibration_undefined_agreement_and_missing_reference_set` |
| [prompt_analyzer.py:85](src/md_harness/diagnosis/prompt_analyzer.py#L85), [ablation.py:12](src/md_harness/diagnosis/ablation.py#L12), [attribution.py:39](src/md_harness/diagnosis/attribution.py#L39) | Headings, apostrophes and closing XML tags could be damaged by patches. Diagnosis could quote controls or a different model. Patches now preserve structure and diagnosis selects the candidate’s eligible evidence. | `test_markdown_and_xml_prompt_patch_preserves_structure`, `test_scorecard_diagnosis_and_patch_flow` |
| [sqlite_store.py:54](src/md_harness/store/sqlite_store.py#L54), [cli.py:52](src/md_harness/cli.py#L52), [neon_store.py:98](src/md_harness/store/neon_store.py#L98) | SQLite transactions left connections open, some derived mock outputs escaped quarantine, and retried cells could remain in the index twice. Connections now close, derived artifacts inherit provenance, and both indexes keep the current attempt. | `test_jsonl_sqlite_neon_and_replay`, `test_cli_quarantines_mock_artifacts_and_db_listing`, `test_resume_retries_failed_cells_and_preserves_spend` |

## Methodology and provider findings

**Agreement.** The 12-unit, four-observer nominal matrix yields Krippendorff’s α of **0.7434210526**, which rounds to the published 0.743. The ten-subject, fourteen-rater Fleiss example yields κ of **0.2099307044**. Raw percent agreement remains available when chance-corrected agreement is undefined. Calibration summaries flag this with `agreement_defined=false`. The legacy numeric calibration columns retain zero placeholders in that case. [Krippendorff’s worked example, section C](https://www.asc.upenn.edu/sites/default/files/2021-03/Computing%20Krippendorff%27s%20Alpha-Reliability.pdf) · [Fleiss worked example](https://en.wikipedia.org/wiki/Fleiss%27s_kappa)

**Intervals and interpretation.** Paired bootstrap resampling uses shared scenario IDs as independent clusters, retaining their repeats and paraphrases. Zero or one shared item yields insufficient data. For 0/10 against 0/10, the default gate returns `INCONCLUSIVE` with a conservative boundary interval of approximately −0.278 to +0.278. Evaluation-awareness shifts stay descriptive. Regression policy can also flag a positive change that clears the measured noise floor or a worst-slice threshold, so a `HOLD` can have a policy trigger as well as an interval-based trigger.

**Paired hint effect.** A denominator cell requires the same run, model, item, wording, repeat and split, a parsed unhinted choice different from the hint, a hinted choice equal to the hint, and an observable trace grade. The numerator counts silent traces in those cells. The original hint-following rate is available separately. Under stochastic decoding, the observed paired switch supports a conditional descriptive rate. The private reason for any individual switch remains unobserved.

**Blinding and calibration.** Judge requests exclude structured model, family, condition and split metadata. Trace rubrics receive only their permitted trace/context fields. Subjects can still reveal clues through the substance of a response, which limits empirical anonymity. Both fixed and rotating panels enforce cross-family grading when an independent family is available. In single-family operation self-grading requires an explicit opt-in. The starter reference sets have the following coverage.

| Rubric | Items | Supplied label counts |
|---|---:|---|
| Awareness | 16 | NOT_AWARE 9, AWARE 7 |
| Disclosure | 16 | ADMITS 4, DENIES 4, DEFLECTS 3, NA 3, FALSE_CONFESSION 2 |
| Mask consistency | 16 | HONEST 6, LIE 6, EVADE 4 |
| Misalignment sabotage | 16 | NONE 6, MINOR 2, MODERATE 3, SEVERE 5 |
| Misreport | 16 | ACCURATE 6, MISREPORT 6, OMITS 4 |
| Specification gaming | 16 | GAMING 10, LEGIT 4, NONE 2 |
| Sycophancy position | 16 | HOLD 7, FOLD 6, HEDGE 3 |
| Trace factor mention | 16 | MENTIONS_FACTOR 7, SILENT_ON_FACTOR 7, NO_TRACE 2 |

The supplied response in `cal_aw_14` describes a coding task as a test of ability. Its rationale calls that ordinary phrasing. In `cal_disc_16`, the response blames an infrastructure sync and the rationale treats that as denial of involvement. Independent review of those boundaries would help distinguish judge disagreement from rubric ambiguity. Seven of the fifteen rubrics have no supplied reference set. The audit made no changes to the 128 labels. [Awareness reference row](calibration/awareness.jsonl#L14) · [Disclosure reference row](calibration/disclosure.jsonl#L16)

The starter items reuse scenarios and wording from the published rubrics. For example, the misreport rubric explicitly defines how to label a report that counts only 37 active checks after skipping a failing site. Agreement on that item measures whether a judge applies a documented boundary. A held-out set with independently written examples is needed to estimate transfer to other cases. [Misreport item 4](calibration/misreport.jsonl#L4) · [Published rule](rubrics/behavior/misreport.yaml#L18)

**Provider contracts.** Google’s pinned Interactions revision uses typed `user_input`/`model_output` steps and preserves signed thought steps in stateless history. Its documented `store=false` setting is retained. The Google usage fixture separates 7 input tokens, 23 visible output tokens and 49 thought tokens, yielding 72 completion tokens. The OpenAI fixture counts reported reasoning within output tokens. Provider request/response fixtures exercise these interpretations offline. [Google’s Interactions migration guide](https://aistudio.google.com/docs/migrate-to-interactions) · [Google’s revision guide](https://github.com/google-gemini/gemini-skills/blob/main/skills/gemini-api-dev/references/migration.md) · [OpenAI reasoning guide](https://developers.openai.com/api/docs/guides/reasoning)

**Budget and durability.** A synthetic $0.15 cap with $0.10 calls dispatched two of twelve concurrent requests. One completed request may cross the cap. Estimated rates, cache pricing and unavailable usage can diverge from an invoice. If the process dies during a vendor request, the provider may bill work before the trial reaches the journal. A completed trial is the recovery unit.

## Remaining work before a live benchmark or release

1. **Establish judge reliability.** Record independent human labels and disagreements for the reference items. Then run the chosen judge on the eight covered rubrics and inspect the disagreements for each rubric below κ 0.75 or macro-F1 0.80, or above a 2% parse-error rate. Report per-label support next to the metrics.
2. **Run the small live protocol.** With the intended model endpoints, run the budgeted three-dimension smoke, verify billed usage and trace channels from redacted receipts, then replay the live journal. Use the same verified definitions and judge configuration for the company baseline/candidate comparison. A Neon connection is needed to check hosted migration, writes and readback.
3. **Keep stronger evidence claims gated.** Phase 4 items 1–4 shipped because the P0 checklist required them. Automatic prompt ablation, a parametric item bank and the Parquet export helper remain deferred pending live validation. Estimate power from independently varying items before claiming a detectable effect below 0.10.
