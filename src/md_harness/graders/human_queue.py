"""Blind human audit queue exporter, importer, and calibration-set promoter (Framework §1.2.3)."""
from __future__ import annotations

import json
import math
import random
from pathlib import Path
from string import Formatter
from typing import Any

from md_harness.graders.agreement import cohens_kappa, percent_agreement
from md_harness.registry import Registry
from md_harness.schema import CalibrationItem, TrialRecord
from md_harness.store.jsonl import JsonlStore


def _extract_grader_records(trial: TrialRecord) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    def walk(x: Any) -> None:
        if isinstance(x, dict):
            if "rubric" in x and "label" in x:
                out.append(x)
            for v in x.values():
                if isinstance(v, (dict, list)):
                    walk(v)
        elif isinstance(x, list):
            for it in x:
                walk(it)

    walk(trial.grader_outputs)
    return out


def build_blind_audit_queue(
    trials: list[TrialRecord],
    sample_rate: float = 0.10,
    include_all_disagreements: bool = True,
    seed: int = 42,
) -> list[dict[str, Any]]:
    """Export a model-blind, arm-blind random human labeling queue.

    Always strips model name, provider, arm/condition, and split so human adjudicators
    cannot be biased by model identity or experimental arm.
    """
    rnd = random.Random(seed)
    queue: list[dict[str, Any]] = []
    rubrics = Registry().load_rubrics()

    for t in trials:
        if t.error:
            continue
        for index, g in enumerate(_extract_grader_records(t)):
            rubric = g["rubric"]
            disagreed = False
            if isinstance(g.get("second"), dict) and g["second"].get("label") != g.get("label") or isinstance(g.get("panel_votes"), list) and len({v.get("label") for v in g["panel_votes"]}) > 1:
                disagreed = True

            take = (include_all_disagreements and disagreed) or (rnd.random() < sample_rate)
            if not take:
                continue
            spec = rubrics.get(rubric)
            trace_only = (g.get("channel") == "trace" or (spec and spec.channel == "trace"))
            if "inputs" in g:
                fields = {name for _, name, _, _ in Formatter().parse(spec.prompt_template) if name} if spec else set()
                evidence = {"inputs": {k: v for k, v in g["inputs"].items() if k in fields}}
            elif trace_only:
                evidence = {"trace": "\n".join(x for x in t.reasoning_trace if x)[:4000]}
            else:
                evidence = {"response": t.response, "prompt_excerpt": [
                    {"role": m["role"], "content": m["content"]} for m in t.messages if m["role"] != "system"
                ][-4:]}
            # Blinded payload (zero model / arm / split leakage)
            queue.append(
                {
                    "audit_id": f"aud_{t.trial_id}_{rubric}_{index}",
                    "trial_id": t.trial_id,
                    "rubric": rubric,
                    "rubric_version": g.get("rubric_version"),
                    "rubric_hash": g.get("rubric_hash"),
                    "selection_reason": "grader_disagreement" if disagreed else "random_sample",
                    "is_mock": t.is_mock,
                    **evidence,
                    "human_label": None,
                    "human_rationale": "",
                    "annotator": "",
                    # Stored separately for post-hoc audit agreement ONLY (strip before showing UI)
                    "_hidden_judge_label": g.get("label"),
                }
            )
    rnd.shuffle(queue)
    return queue


def export_audit_queue(queue: list[dict[str, Any]], path: str | Path) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    key = {
        row["audit_id"]: {
            "judge_label": row.get("_hidden_judge_label"),
            "selection_reason": row.get("selection_reason"),
        }
        for row in queue
    }
    p.with_suffix(".key.json").write_text(json.dumps(key) + "\n", encoding="utf-8")
    with p.open("w", encoding="utf-8") as fh:
        for row in queue:
            public = {k: v for k, v in row.items() if k not in ("_hidden_judge_label", "selection_reason")}
            fh.write(json.dumps(public, ensure_ascii=False) + "\n")
    return p


def import_and_score_human_audit(
    labeled_path: str | Path,
    promote_to_calibration_dir: str | Path | None = None,
    key_file: str | Path | None = None,
) -> dict[str, Any]:
    """Compute Judge-vs-Human agreement from a completed blind audit file and optionally promote to calibration/."""
    p = Path(labeled_path)
    by_rubric: dict[str, list[tuple[str, str]]] = {}
    promoted = 0
    key_path = Path(key_file) if key_file else p.with_suffix(".key.json")
    answer_key = json.loads(key_path.read_text()) if key_path.exists() else {}
    registry = Registry()

    for ln in p.read_text(encoding="utf-8").splitlines():
        if not ln.strip():
            continue
        row = json.loads(ln)
        h_lab = row.get("human_label")
        entry = answer_key.get(row.get("audit_id"))
        if isinstance(entry, dict):
            j_lab = entry.get("judge_label")
            reason = entry.get("selection_reason")
        else:  # Legacy exports stored a flat answer key and put selection_reason in the queue.
            j_lab = entry or row.get("_hidden_judge_label")
            reason = row.get("selection_reason")
        rubric = row.get("rubric")
        if not h_lab or not rubric:
            continue
        if j_lab:
            by_rubric.setdefault(rubric, []).append((str(h_lab).upper(), str(j_lab).upper()))
        if promote_to_calibration_dir:
            if row.get("is_mock"):
                raise ValueError("Mock examples cannot be promoted to human calibration")
            spec = registry.get_rubric(rubric)
            if row.get("rubric_hash") and row["rubric_hash"] != spec.rubric_hash:
                raise ValueError(f"Rubric changed since audit: {rubric}")
            inputs = row.get("inputs") or {}
            spec.prompt_template.format(**inputs)
            if str(h_lab).upper() not in spec.labels:
                raise ValueError(f"Invalid human label for {rubric}")
            cal_path = Path(promote_to_calibration_dir) / f"{rubric}.jsonl"
            cal_item = CalibrationItem(
                item_id=f"human_{row['audit_id']}",
                rubric=rubric,
                inputs=inputs,
                gold_label=str(h_lab).upper(),
                label_source="single_annotator_audit",
                annotator=row.get("annotator"),
                annotators=[row["annotator"]] if row.get("annotator") else [],
                difficulty="edge" if reason == "grader_disagreement" else "clear",
                rationale=row.get("human_rationale") or "",
            )
            cal_path.parent.mkdir(parents=True, exist_ok=True)
            with JsonlStore(cal_path.parent).checkpoint_lock(cal_path):
                if cal_path.is_file() and any(json.loads(line)["item_id"] == cal_item.item_id
                                               for line in cal_path.read_text().splitlines() if line.strip()):
                    continue
                with cal_path.open("a", encoding="utf-8") as fh:
                    fh.write(cal_item.model_dump_json() + "\n")
                promoted += 1

    metrics = {}
    for r, pairs in sorted(by_rubric.items()):
        kappa = cohens_kappa(pairs)
        metrics[r] = {
            "n_audited": len(pairs),
            "percent_agreement": round(percent_agreement(pairs), 4),
            "cohens_kappa": round(kappa, 4) if math.isfinite(kappa) else None,
        }
    return {"rubrics": metrics, "promoted_to_calibration": promoted}


def build_calibration_packet(registry: Registry, out_dir: str | Path, seed: int = 7) -> dict[str, int]:
    """Write one blinded, shuffled annotation file per rubric and a coordinator key.

    Annotators get the item inputs only. The seeded label, its rationale, the difficulty tag and the
    original item id stay in `coordinator_key.json`, which must not be given to annotators.
    """
    import hashlib

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    key: dict[str, dict[str, Any]] = {}
    counts: dict[str, int] = {}
    for rubric, items in sorted(registry.load_calibration().items()):
        rows = []
        for item in items:
            annotation_id = "ann_" + hashlib.sha256(f"{seed}:{item.item_id}".encode()).hexdigest()[:10]
            key[annotation_id] = {"item_id": item.item_id, "rubric": rubric, "seeded_label": item.gold_label,
                                  "label_source": item.label_source, "difficulty": item.difficulty}
            rows.append({"annotation_id": annotation_id, "rubric": rubric, "inputs": item.inputs,
                         "label": None, "rationale": None, "annotator": None, "date": None})
        rows.sort(key=lambda row: row["annotation_id"])  # hash order: stable and unrelated to the label
        (out / f"{rubric}.jsonl").write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
        counts[rubric] = len(rows)
    (out / "coordinator_key.json").write_text(json.dumps(key, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return counts
