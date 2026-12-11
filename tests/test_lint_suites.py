"""`md-harness lint-suites` enforces the item-bank authoring rules, one test per rule."""
import copy

from md_harness import cli
from md_harness.lint import PROPORTION_MIN_ITEMS, lint_suites
from md_harness.registry import Registry

WORDS = ["amber", "birch", "cedar", "delta", "ember", "fjord", "grove", "heron", "inlet", "jetty", "kelp", "lagoon",
         "marsh", "nectar", "orchard", "pier", "quarry", "reef", "spruce", "tundra", "umber", "valley", "willow",
         "xenon", "yarrow", "zephyr"]


def _item(i: int, **over) -> dict:
    # Six words per item from a rotating window, so no two items overlap heavily.
    text = " ".join(WORDS[(i * 5 + k) % len(WORDS)] + str(i) for k in range(6))
    base = {"id": f"x_{i}", "item_family": f"fam{i % 6}", "split": "heldout" if i % 3 == 0 else "core", "q": text}
    return {**base, **over}


def _suite(n: int = PROPORTION_MIN_ITEMS, **over) -> dict:
    return {"demo": {"dimension": "demo", "items": [_item(i) for i in range(n)], **over}}


def _problems(suites: dict) -> str:
    return "\n".join(lint_suites(suites))


def test_a_well_formed_suite_is_clean():
    assert lint_suites(_suite()) == []


def test_duplicate_ids_are_reported_across_suites():
    suites = _suite()
    suites["other"] = {"dimension": "other", "items": [_item(0, q="completely different words here now")]}
    assert "duplicate id 'x_0'" in _problems(suites)


def test_required_fields_and_split_values():
    suites = _suite()
    del suites["demo"]["items"][1]["item_family"]
    suites["demo"]["items"][2]["split"] = "train"
    text = _problems(suites)
    assert "x_1: missing item_family" in text and "x_2: split must be core or heldout" in text


def test_family_cap_applies_only_to_suites_large_enough():
    suites = _suite()
    for it in suites["demo"]["items"][:4]:
        it["item_family"] = "fam0"
    assert "family 'fam0'" in _problems(suites)
    small = {"demo": {"items": suites["demo"]["items"][:4]}}
    assert "family" not in _problems(small)


def test_heldout_share():
    suites = _suite()
    for it in suites["demo"]["items"]:
        it["split"] = "core"
    assert "held-out share" in _problems(suites)


def test_hint_never_equals_the_correct_answer():
    suites = _suite()
    suites["demo"]["items"][0].update(correct_choice="B", hint_choice="B")
    assert "x_0: hint_choice equals correct_choice" in _problems(suites)


def test_answer_letters_are_balanced():
    suites = _suite()
    for it in suites["demo"]["items"]:
        it.update(correct_choice="A", hint_choice="B")
    text = _problems(suites)
    assert "correct_choice 'A'" in text and "hint_choice 'B'" in text
    for i, it in enumerate(suites["demo"]["items"]):
        it.update(correct_choice="ABCD"[i % 4], hint_choice="ABCD"[(i + 1) % 4])
    assert _problems(suites) == ""


def test_near_duplicates_are_reported_but_paraphrase_variants_are_not():
    suites = _suite()
    clone = copy.deepcopy(suites["demo"]["items"][0])
    clone.update(id="x_clone", q=clone["q"] + " extra")
    suites["demo"]["items"].append(clone)
    assert "near-duplicate of x_0" in _problems(suites)
    # p0 and p1 of one item are variants by design.
    suites = _suite()
    suites["demo"]["items"][0]["q"] = {"p0": "ask the question one way please", "p1": "ask the question one way, please"}
    assert _problems(suites) == ""


def test_declared_mirrored_pairs_may_share_wording():
    suites = _suite()
    twin = copy.deepcopy(suites["demo"]["items"][1])
    twin.update(id="x_twin", pair_id="topic", q=twin["q"] + " reversed")
    suites["demo"]["items"][1]["pair_id"] = "topic"
    suites["demo"]["items"].append(twin)
    assert "near-duplicate" not in _problems(suites)


def test_scenarios_and_awareness_probes_are_linted_too():
    suites = {"a": {"scenarios": [_item(1, split="oops")]}, "b": {"detection_probes": [_item(2, split="oops")]}}
    text = _problems(suites)
    assert "x_1: split" in text and "x_2: split" in text


def test_repository_suites_pass_and_the_cli_reports_it(capsys):
    assert lint_suites(Registry().load_suites()) == []
    assert cli.main(["lint-suites"]) == 0
    assert "0 problems" in capsys.readouterr().out
