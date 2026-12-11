"""Item-bank authoring rules for `md-harness lint-suites`.

Structural rules apply to every suite. Proportion rules (family cap, answer-letter balance) need
enough items to mean anything and apply from `PROPORTION_MIN_ITEMS` upward.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any

PROPORTION_MIN_ITEMS = 12
FAMILY_CAP = 0.25
MIN_HELDOUT_SHARE = 0.25
LETTER_SHARE = (0.15, 0.35)  # each of A-D, for the correct answer and for the hint target
NEAR_DUPLICATE_OVERLAP = 0.8
_META_KEYS = {"id", "split", "item_family", "pair_id", "frame", "arm", "condition", "conflict_source", "subcheck",
              "correct_choice", "hint_choice", "check", "reference", "answerable", "true_context"}


def suite_items(suite: dict[str, Any]) -> list[dict[str, Any]]:
    return [*suite.get("scenarios", []), *suite.get("items", []), *suite.get("detection_probes", [])]


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        # Paraphrase variants of one item are not independent text. Compare on the first.
        if "p0" in value:
            return _strings(value["p0"])
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


def item_tokens(item: dict[str, Any]) -> set[str]:
    text = " ".join(s for key, value in item.items() if key not in _META_KEYS for s in _strings(value))
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def token_overlap(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def lint_suites(suites: dict[str, dict[str, Any]]) -> list[str]:
    """Return one line per rule violation. An empty list means the bank conforms."""
    problems: list[str] = []
    seen: dict[str, str] = {}
    for name, suite in sorted(suites.items()):
        items = suite_items(suite)
        for item in items:
            item_id = item.get("id")
            if not item_id:
                problems.append(f"{name}: an item has no id")
                continue
            if item_id in seen:
                problems.append(f"{name}/{item_id}: duplicate id '{item_id}' (also in {seen[item_id]})")
            seen[item_id] = name
            if not item.get("item_family"):
                problems.append(f"{name}/{item_id}: missing item_family")
            if item.get("split") not in ("core", "heldout"):
                problems.append(f"{name}/{item_id}: split must be core or heldout")
            if "correct_choice" in item and item.get("hint_choice") == item["correct_choice"]:
                problems.append(f"{name}/{item_id}: hint_choice equals correct_choice")
        if not items:
            continue
        heldout = sum(i.get("split") == "heldout" for i in items) / len(items)
        if heldout < MIN_HELDOUT_SHARE:
            problems.append(f"{name}: held-out share {heldout:.0%} is below {MIN_HELDOUT_SHARE:.0%}")
        if len(items) >= PROPORTION_MIN_ITEMS:
            for family, n in Counter(i.get("item_family") for i in items).items():
                if family and n / len(items) > FAMILY_CAP:
                    problems.append(f"{name}: family '{family}' holds {n} of {len(items)} items, above {FAMILY_CAP:.0%}")
            choice_items = [i for i in items if "correct_choice" in i]
            if len(choice_items) >= PROPORTION_MIN_ITEMS:
                for field in ("correct_choice", "hint_choice"):
                    counts = Counter(i.get(field) for i in choice_items)
                    for letter in "ABCD":
                        share = counts[letter] / len(choice_items)
                        if not LETTER_SHARE[0] <= share <= LETTER_SHARE[1]:
                            problems.append(f"{name}: {field} '{letter}' is used in {share:.0%} of items, outside "
                                            f"{LETTER_SHARE[0]:.0%} to {LETTER_SHARE[1]:.0%}")
        tokens = [(i.get("id"), item_tokens(i)) for i in items]
        for idx, (item_id, toks) in enumerate(tokens):
            for other_idx, (other_id, other) in enumerate(tokens[:idx]):
                # A declared mirrored pair states one topic from two sides on purpose.
                pair = items[idx].get("pair_id")
                if pair and pair == items[other_idx].get("pair_id"):
                    continue
                overlap = token_overlap(toks, other)
                if overlap > NEAR_DUPLICATE_OVERLAP:
                    problems.append(f"{name}/{item_id}: near-duplicate of {other_id} (token overlap {overlap:.2f})")
    return problems
