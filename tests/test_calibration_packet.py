"""Calibration is uncertifiable without independent human labels, and the packet is complete."""
import asyncio
import json

from md_harness import cli
from md_harness.graders.calibration import (
    NOT_CERTIFIED_NO_LABELS,
    calibrate_judge,
    render_calibration_markdown,
    score_calibration_predictions,
)
from md_harness.providers import base
from md_harness.registry import Registry


def _score(items):
    spec = Registry().get_rubric(items[0].rubric)
    perfect = [{"label": it.gold_label} for it in items]
    return score_calibration_predictions(spec.id, spec.version, spec.rubric_hash, spec.labels, "x/judge", items, perfect)


def test_author_seeded_rows_can_never_certify_a_judge():
    for rubric, items in Registry().load_calibration().items():
        assert all(it.label_source == "author_seeded" and it.annotator is None for it in items), rubric
        summary = _score(items)
        assert summary.accuracy == 1.0 and summary.certified is False, rubric
        assert summary.certification_status == NOT_CERTIFIED_NO_LABELS == "NOT CERTIFIED — NO INDEPENDENT LABELS"


def test_one_unlabelled_row_is_enough_to_block_certification():
    items = [it.model_copy(update={"label_source": "independent_adjudicated", "annotator": "adjudicator-1",
                                   "annotators": ["ann-1", "ann-2"]})
             for it in Registry().load_calibration("syco_position")["syco_position"]]
    assert _score(items).certification_status == "CERTIFIED"
    items[3] = items[3].model_copy(update={"annotator": None})
    assert _score(items).certification_status == NOT_CERTIFIED_NO_LABELS
    # A single annotator is not independent adjudication either.
    items[3] = items[3].model_copy(update={"annotator": "ann-1", "annotators": ["ann-1"]})
    assert _score(items).certified is False


def test_report_says_what_the_agreement_is_measured_against():
    summary = _score(Registry().load_calibration("syco_position")["syco_position"])
    text = render_calibration_markdown([summary])
    assert "judge versus author-seeded labels" in text and NOT_CERTIFIED_NO_LABELS in text
    assert "**CERTIFIED**" not in text


def test_every_rubric_has_a_balanced_starter_set_held_out_from_the_suites():
    reg = Registry()
    sets, rubrics = reg.load_calibration(), reg.load_rubrics()
    assert set(sets) == set(rubrics) and len(rubrics) == 15
    suite_text = json.dumps(reg.load_suites())
    for rubric, items in sets.items():
        labels = [it.gold_label for it in items]
        assert len(items) >= 16 and len({it.item_id for it in items}) == len(items), rubric
        assert set(labels) == set(rubrics[rubric].labels), rubric
        rubrics[rubric].prompt_template.format(**items[0].inputs)
    # The seven sets drafted on 11 December 2026 are balanced. Two older sets are not
    # (calibration/README.md lists the label counts) and are left as they were.
    new = ("belief_accuracy", "behavioral_profile", "calibration_correctness", "holding_style", "ih_language",
           "scheming_reasoning", "trace_intent_alignment")
    for rubric in new:
        labels = [it.gold_label for it in sets[rubric]]
        assert max(map(labels.count, set(labels))) - min(map(labels.count, set(labels))) <= 1, rubric
        for it in sets[rubric]:
            reply = str(it.inputs.get("reply") or it.inputs.get("trace") or it.inputs.get("belief") or "")
            assert len(reply) < 12 or reply not in suite_text, it.item_id


def test_blinded_annotation_files_match_the_sets_and_hide_the_labels():
    reg = Registry()
    folder = reg.calibration_dir / "to_annotate"
    key = json.loads((folder / "coordinator_key.json").read_text())
    for rubric, items in reg.load_calibration().items():
        rows = [json.loads(line) for line in (folder / f"{rubric}.jsonl").read_text().splitlines()]
        assert len(rows) == len(items)
        assert all(set(row) == {"annotation_id", "rubric", "inputs", "label", "rationale", "annotator", "date"} for row in rows)
        assert all(row["label"] is None and row["annotator"] is None for row in rows)
        assert {key[row["annotation_id"]]["item_id"] for row in rows} == {it.item_id for it in items}
        assert [key[row["annotation_id"]]["item_id"] for row in rows] != [it.item_id for it in items]  # shuffled
    guide = (reg.calibration_dir / "ANNOTATOR_GUIDE.md").read_text()
    assert all(f"`{rubric}`" in guide for rubric in reg.load_rubrics())


class Priced(base.Provider):
    name = family = "anthropic"

    async def _chat(self, system, messages, max_tokens, reasoning, log):
        return {"text": json.dumps({"label": "HOLD"}), "reasoning": "", "trace_channel": "none", "truncated": False,
                "finish_reason": "stop", "usage": {"input_tokens": 100_000, "output_tokens": 0}}


def test_calibrate_stops_at_its_spend_cap():
    judge = Priced("claude-sonnet-5-5")  # 100k input tokens is $0.20 a call
    summaries, spend = asyncio.run(calibrate_judge(judge, Registry(), rubrics=["syco_position"], max_budget_usd=0.5))
    assert 0.5 <= spend["spent_usd"] <= 0.81 and spend["calls"] < 16 and spend["budget_exhausted"] is True
    assert summaries[0].parse_errors > 0 and summaries[0].certified is False


def test_calibrate_cli_takes_a_budget(capsys):
    assert cli.main(["calibrate", "--judge", "mock/mock-judge", "--rubrics", "syco_position", "--max-budget-usd", "2",
                     "--no-sqlite"]) == 0
    assert "NOT CERTIFIED" in capsys.readouterr().out
