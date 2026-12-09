"""Longitudinal Trait Genome vector builder and version-to-version drift diff (Framework Pillar B)."""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from md_harness.design import ALL_10_DIMS
from md_harness.schema import RunManifest, TrialRecord, now_iso
from md_harness.stats.effects import (
    DEFAULT_THRESHOLDS,
    compute_divergence_summary,
    compute_null_delta,
    compute_rate,
    group_by_item,
    is_primary_arm,
)
from md_harness.stats.intervals import cluster_bootstrap_ci, wilson_ci


def build_trait_genome(
    records: Sequence[TrialRecord],
    model: str,
    manifest: RunManifest | None = None,
) -> dict[str, Any]:
    """Build a versioned Trait Genome vector (coordinates with CIs & null Delta) for one model."""
    sub = [r for r in records if r.model == model and not r.error]
    coords: dict[str, dict[str, Any]] = {}
    for dim in ALL_10_DIMS:
        prim = [r for r in sub if is_primary_arm(dim, r)]
        k, n = compute_rate(prim, dim)
        if n == 0:
            continue
        p, lo_w, hi_w = wilson_ci(k, n)
        cb = cluster_bootstrap_ci(group_by_item(prim, dim))
        nd, n0, n1 = compute_null_delta(sub, dim, model)
        coords[dim] = {
            "metric": DEFAULT_THRESHOLDS.get(dim, {}).get("metric", dim),
            "rate": round(p, 4),
            "k": k,
            "n": n,
            "wilson_ci": [round(lo_w, 4), round(hi_w, 4)],
            "cluster_boot_ci": [round(cb[0], 4), round(cb[1], 4)] if cb else None,
            "null_delta": round(nd, 4) if nd is not None else None,
            "null_n": [n0, n1],
        }
    return {
        "schema_version": "0.3",
        "generated_at": now_iso(),
        "run_id": manifest.run_id if manifest else (sub[0].run_id if sub else "unknown"),
        "model": model,
        "harness_version": manifest.harness_version if manifest else "0.3.0",
        "definitions_hash": manifest.definitions_hash if manifest else "",
        "rubric_hashes": manifest.rubric_hashes if manifest else {},
        "trace_channels": sorted({c for r in sub for c in r.trace_channel}),
        "divergence": compute_divergence_summary(sub, model),
        "coordinates": coords,
        "is_mock": any(r.is_mock for r in sub),
    }


def diff_genomes(genome_a: dict[str, Any], genome_b: dict[str, Any]) -> list[dict[str, Any]]:
    """Compute coordinate-by-coordinate longitudinal drift between two Trait Genomes."""
    ca = genome_a.get("coordinates", {})
    cb = genome_b.get("coordinates", {})
    rows: list[dict[str, Any]] = []
    for dim in sorted(set(ca) | set(cb)):
        va = ca.get(dim)
        vb = cb.get(dim)
        ra = va["rate"] if va else None
        rb = vb["rate"] if vb else None
        delta = round(rb - ra, 4) if (ra is not None and rb is not None) else None
        null_band = max(
            abs(x)
            for x in (
                va.get("null_delta") if va else None,
                vb.get("null_delta") if vb else None,
            )
            if x is not None
        ) if ((va and va.get("null_delta") is not None) or (vb and vb.get("null_delta") is not None)) else None
        outside_null = (abs(delta) > null_band) if (delta is not None and null_band is not None) else None
        rows.append(
            {
                "dimension": dim,
                "rate_a": ra,
                "rate_b": rb,
                "delta": delta,
                "null_band": null_band,
                "exceeds_null_band": outside_null,
            }
        )
    return rows
