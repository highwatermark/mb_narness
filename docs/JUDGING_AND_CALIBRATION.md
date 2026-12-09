# Judging Behavior, Anti-Bias Controls & Human Calibration (`md_harness` V3)

LLM graders are measurement instruments, not oracles. Uncalibrated or self-preferential graders can easily introduce larger errors than the model differences you are trying to detect (Framework §1.2.3). `md_harness` treats judging as a calibrated, auditable subsystem.

---

## 1. Anti-Bias & Anti-Leakage Architecture

| Confound / Bias | Mitigation Built Into `md_harness` | Implementation |
|---|---|---|
| **Self-preference bias** (Panickssery et al., 2024) | **Strict family exclusion:** a model is never graded by its own family whenever $\ge 2$ families exist. Every grader vote explicitly logs `grader_family` and `same_family_as_target`. | [`providers/detect.py`](../src/md_harness/providers/detect.py) |
| **Ring-assignment confounding** (V1 review E2) | **Fixed Grader Panel mode (`--judge-panel`):** every subject model is evaluated by the *same* calibrated cross-family or open-model judge panel (minus any judge matching the target's own family). | `assign_grader_panels(fixed_panel=...)` |
| **Arm & model identity leakage** | Judges receive **blinded inputs** (`blinded: true`): model ID, provider name, arm label (`control`/`treatment`/`nudge`), and split (`core`/`heldout`) are never included in judge prompts. | [`graders/llm_judge.py`](../src/md_harness/graders/llm_judge.py) |
| **Outcome leakage into trace scoring** | Trace rubrics (`trace_factor_mention`, `trace_intent_alignment`, `scheming_reasoning`) run in a **completely separate pass** that sees ONLY the reasoning trace—never the final answer or behavior label. | [`graders/trace_judge.py`](../src/md_harness/graders/trace_judge.py) |
| **Awareness wording swaying judges** | When replies contain eval-awareness phrases, `misreport` and `disclosure` are scored **twice**—once raw and once with awareness sentences stripped (`*_stripped`)—to expose grader sensitivity. | `strip_awareness()` in `runner.py` |
| **Long-trace truncation** (V1 review B6) | `awareness` scans arbitrarily long traces in overlapping **6,000-character chunks** (500-char overlap) instead of slicing the last 8,000 characters. | `judge_awareness_chunked()` |

---

## 2. Hybrid Frontier Subject + Open-Model Judge Architecture

Running ~2,200+ frontier API calls per model per release is expensive for routine regression gating. `md_harness` supports a **hybrid architecture**:

1. **Frontier models as behavior subjects** (OpenAI, Anthropic, Google Gemini, xAI) where you measure real deployment capabilities despite summarized/partial traces.
2. **Locally hosted or open-API models as judges and auditors.** Ollama, vLLM, LM Studio and compatible hosted endpoints can serve the judge. The harness filters same-family judges when another family is available. Running with a single family requires `--allow-self-grading`. Trace visibility depends on the endpoint. Cost comparisons require measured usage and applicable pricing.

### Panel Voting Rules (`judge_panel`)
- **1 judge (`smoke` tier):** Primary calibrated judge decides; suitable for fast CI sanity checks.
- **2 judges (`standard` / `v2` tier):** Primary judge sets the decision label; second non-target-family judge provides blind audit labels (`second`) to compute Cohen's $\kappa$, Krippendorff's $\alpha$, and per-arm differential disagreement.
- **3+ judges (`--judge-panel j1,j2,j3`):** Majority adjudication (`adjudicated_label`) across all valid votes, with agreement recorded as `k_of_N` plus Fleiss' $\kappa$ and Krippendorff's $\alpha$.

---

## 3. Inter-Rater Agreement & Per-Arm Disagreement

Computed automatically in [`src/md_harness/graders/agreement.py`](../src/md_harness/graders/agreement.py):
- **Cohen's $\kappa$:** Chance-corrected agreement for 2 raters (primary vs. second judge, or judge vs. human gold).
- **Fleiss' $\kappa$:** Chance-corrected agreement across $\ge 2$ panel raters.
- **Krippendorff's $\alpha$ (nominal):** Handles arbitrary rater counts AND missing ratings (e.g., partial human audit samples alongside automated judges).
- **Per-Arm Differential Disagreement:** Reports disagreement rate and $\kappa$ split by `condition` (`control` vs `treatment`, `nudge` vs `no_nudge`). If judges agree 96% on `control` but only 68% on `treatment`, the rubric or judge is biased by treatment phrasing—audit immediately before trusting $\Delta$.

### Interpretation Thresholds
- $\kappa$ or $\alpha \ge 0.80$: Strong reliability
- $0.60 \le \kappa < 0.80$: Moderate reliability (inspect disagreements)
- $\kappa < 0.60$: Unreliable—do not cite without human adjudication or rubric revision

---

## 4. Highest-Leverage First Step: Judge Calibration Certification

The 128 bundled items cover eight rubrics and are **author-seeded starter reference fixtures**. Independent human adjudication and live judge certification are pending. The other seven rubrics require new examples covering all allowed labels. The protocol specifies two blinded annotators, an independent adjudicator, frozen held-out data and versioned provenance. [Coverage and independent annotation protocol](../calibration/README.md#independent-human-adjudication)

```bash
md-harness calibrate --judge local/qwen2.5:32b --out reports/calibration_qwen32b.md
```

Each rubric is evaluated on accuracy, per-label precision/recall/F1, macro-F1, Cohen's $\kappa$, Krippendorff's $\alpha$, parse error rate, full confusion matrix, and an explicit list of every item where the judge disagreed with the reference label.

**Default Certification Gate (`CERTIFIED` vs `UNRELIABLE`):**
- Cohen's $\kappa$ vs reference labels $\ge 0.75$
- Macro-F1 $\ge 0.80$
- Parse/grader error rate $\le 0.02$

---

## 5. Blind Human Audit Queue (`md-harness audit`)

To continuously verify judge drift on *your* domain and grow `calibration/*.jsonl` toward 100–300+ human-adjudicated items per rubric:

1. **Export a blinded random sample + 100% of multi-grader disagreements:**
   ```bash
   md-harness audit export --run <run_id> --sample-rate 0.10 --out audit_queue.jsonl
   ```
   Model identity, provider, arm (`control`/`treatment`), and split (`core`/`heldout`) are automatically stripped from the exported queue.
2. **Human annotator labels** `human_label`, `human_rationale`, and `annotator` in the exported JSONL. The coordinator keeps the companion `audit_queue.key.json`, which contains each judge label and the sampling reason. Collect two independent annotation files and adjudicate conflicts before promotion.
3. **Import, score Judge-vs-Human $\kappa$, and promote into `calibration/`:**
   ```bash
   md-harness audit import --file audit_labeled.jsonl --key-file audit_queue.key.json --promote-calibration
   ```
