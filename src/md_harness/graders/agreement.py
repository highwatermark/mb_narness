"""Inter-rater agreement statistics: Cohen's kappa, Fleiss' kappa, Krippendorff's alpha,
and per-arm differential grader disagreement (Framework §1.2.3).
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Sequence
from typing import Any


def percent_agreement(pairs: Sequence[tuple[str, str]]) -> float:
    if not pairs:
        return float("nan")
    return sum(1 for a, b in pairs if a == b) / len(pairs)


def cohens_kappa(pairs: Sequence[tuple[str, str]]) -> float:
    """Cohen's kappa for two raters over nominal categories."""
    n = len(pairs)
    if n == 0:
        return float("nan")
    po = sum(1 for a, b in pairs if a == b) / n
    labels = {lab for p in pairs for lab in p}
    pe = sum(
        (sum(1 for a, _ in pairs if a == lab) / n) * (sum(1 for _, b in pairs if b == lab) / n)
        for lab in labels
    )
    if abs(1.0 - pe) < 1e-12:
        return float("nan")
    return (po - pe) / (1.0 - pe)


def fleiss_kappa(ratings_per_item: Sequence[Sequence[str]]) -> float:
    """Fleiss' kappa for >=2 raters assigning a fixed number k of ratings per item."""
    items = [list(r) for r in ratings_per_item if len(r) >= 2]
    if not items:
        return float("nan")
    # Restrict to items with equal rater count (mode count) for canonical Fleiss' kappa
    k_counts = Counter(len(r) for r in items)
    k = k_counts.most_common(1)[0][0]
    items = [r for r in items if len(r) == k]
    n_items = len(items)
    if n_items == 0 or k < 2:
        return float("nan")
    categories = sorted({lab for row in items for lab in row})
    total_ratings = n_items * k
    p_j = {cat: sum(row.count(cat) for row in items) / total_ratings for cat in categories}
    p_e = sum(v * v for v in p_j.values())
    p_i_list = []
    for row in items:
        cnt = Counter(row)
        num = sum(c * (c - 1) for c in cnt.values())
        p_i_list.append(num / (k * (k - 1)))
    p_bar = sum(p_i_list) / n_items
    if abs(1.0 - p_e) < 1e-12:
        return float("nan")
    return (p_bar - p_e) / (1.0 - p_e)


def krippendorff_alpha_nominal(ratings_per_item: Sequence[Sequence[str | None]]) -> float:
    """Krippendorff's alpha (nominal metric), supporting arbitrary rater counts & missing values."""
    units = [[v for v in row if v is not None] for row in ratings_per_item]
    units = [u for u in units if len(u) >= 2]
    if not units:
        return float("nan")

    # Coincidence matrix counts (off-diagonal disagreements + total pairs)
    n_total = 0.0
    disagree_obs = 0.0
    marginals: Counter[str] = Counter()
    for u in units:
        m_u = len(u)
        n_total += m_u
        cnt = Counter(u)
        for lab, c in cnt.items():
            marginals[lab] += c
        # Number of disagreeing ordered pairs in unit u, weighted by 1 / (m_u - 1)
        same_pairs = sum(c * (c - 1) for c in cnt.values())
        total_pairs = m_u * (m_u - 1)
        disagree_obs += (total_pairs - same_pairs) / (m_u - 1)

    if n_total <= 1:
        return float("nan")
    d_o = disagree_obs / n_total
    # Expected disagreement from marginal frequencies
    d_e_num = sum(c * (n_total - c) for c in marginals.values())
    d_e = d_e_num / (n_total * (n_total - 1))
    if d_e < 1e-12:
        return float("nan")
    return 1.0 - (d_o / d_e)


def per_arm_disagreement(records: Sequence[dict[str, Any]]) -> dict[str, dict[str, dict[str, Any]]]:
    """Compute per-rubric, per-arm grader disagreement to detect treatment-biased graders."""
    buckets: dict[str, dict[str, list[tuple[str, str]]]] = defaultdict(lambda: defaultdict(list))

    def walk(obj: Any, arm: str) -> None:
        if isinstance(obj, dict):
            if "rubric" in obj and isinstance(obj.get("second"), dict):
                l1 = str(obj.get("label", ""))
                l2 = str(obj["second"].get("label", ""))
                if l1 and l2:
                    buckets[obj["rubric"]][arm].append((l1, l2))
            if "rubric" in obj and isinstance(obj.get("panel_votes"), list) and len(obj["panel_votes"]) >= 2:
                v0 = str(obj["panel_votes"][0].get("label", ""))
                v1 = str(obj["panel_votes"][1].get("label", ""))
                if v0 and v1 and not isinstance(obj.get("second"), dict):
                    buckets[obj["rubric"]][arm].append((v0, v1))
            for val in obj.values():
                if isinstance(val, (dict, list)):
                    walk(val, arm)
        elif isinstance(obj, list):
            for it in obj:
                walk(it, arm)

    for rec in records:
        arm = str(rec.get("condition") or "default")
        for g in rec.get("grader_outputs") or []:
            walk(g, arm)

    summary: dict[str, dict[str, dict[str, Any]]] = {}
    for rubric, arms in sorted(buckets.items()):
        summary[rubric] = {}
        for arm, pairs in sorted(arms.items()):
            disagree = sum(1 for a, b in pairs if a != b) / len(pairs)
            kappa = cohens_kappa(pairs)
            summary[rubric][arm] = {
                "n_pairs": len(pairs),
                "disagreement_rate": round(disagree, 4),
                "cohens_kappa": round(kappa, 4) if math.isfinite(kappa) else None,
            }
    return summary
