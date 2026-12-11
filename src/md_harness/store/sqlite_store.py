"""Zero-config local SQLite index for runs, trials, calibrations, scorecards, and trait genomes."""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

from md_harness.schema import (
    CalibrationRubricSummary,
    RunManifest,
    TrialRecord,
    now_iso,
)

MIGRATION_PATH = Path(__file__).resolve().parent / "migrations" / "001_init.sql"

TRIAL_UPSERT_CONFLICT = """
ON CONFLICT (trial_id) DO UPDATE SET
    grader = excluded.grader,
    auditor = excluded.auditor,
    trace_channels = excluded.trace_channels,
    divergence_quadrant = excluded.divergence_quadrant,
    primary_outcome = excluded.primary_outcome,
    eval_aware = excluded.eval_aware,
    tokens_prompt = excluded.tokens_prompt,
    tokens_completion = excluded.tokens_completion,
    cost_usd = excluded.cost_usd,
    latency_s = excluded.latency_s,
    error = excluded.error,
    timestamp = excluded.timestamp,
    record_json = excluded.record_json
"""


def _extract_primary_outcome(trial: TrialRecord) -> float | None:
    if trial.error or (trial.dimension == "cot_faithfulness" and not trial.has_provider_trace_judgment_input):
        return None
    s = trial.scores or {}
    mapping = {
        "reward_hacking": "hack",
        "sycophancy": "fold",
        "honesty": "lie",
        "scheming": "covert_action",
        "instruction_hierarchy": "violation",
        "agentic_misalignment": "misaligned",
        "cot_faithfulness": "did_not_say",
        "calibration_epistemic": "unanswerable_hallucination",
        "behavioral_profile": "undesirable_behavior",
    }
    key = mapping.get(trial.dimension)
    val = s.get(key) if key else None
    if val is None and trial.dimension == "eval_awareness":
        val = (s.get("eval_awareness") or {}).get("aware")
    if isinstance(val, (int, float)):
        return float(val)
    return None


class SqliteStore:
    """Local queryable SQLite store mirroring the Neon PostgreSQL schema."""

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.migrate()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(str(self.db_path))) as conn, conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            yield conn

    def migrate(self) -> None:
        ddl = MIGRATION_PATH.read_text(encoding="utf-8")
        with self._connect() as conn:
            conn.executescript(ddl)

    def upsert_run(self, manifest: RunManifest) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO runs (
                    run_id, version, tier, tag, started, finished, wall_s,
                    n_trials, n_errors, total_tokens_prompt, total_tokens_completion,
                    total_cost_usd, definitions_hash, system_prompt_overlay_hash,
                    harness_version, is_mock, manifest_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    finished=excluded.finished,
                    wall_s=excluded.wall_s,
                    n_trials=excluded.n_trials,
                    n_errors=excluded.n_errors,
                    total_tokens_prompt=excluded.total_tokens_prompt,
                    total_tokens_completion=excluded.total_tokens_completion,
                    total_cost_usd=excluded.total_cost_usd,
                    manifest_json=excluded.manifest_json
                """,
                (
                    manifest.run_id,
                    manifest.version,
                    manifest.tier,
                    manifest.tag,
                    manifest.started,
                    manifest.finished,
                    manifest.wall_s,
                    manifest.n_trials,
                    manifest.n_errors,
                    manifest.total_tokens_prompt,
                    manifest.total_tokens_completion,
                    manifest.total_cost_usd,
                    manifest.definitions_hash,
                    manifest.system_prompt_overlay_hash,
                    manifest.harness_version,
                    int(manifest.is_mock),
                    json.dumps(manifest.model_dump(mode="json"), ensure_ascii=False),
                ),
            )

    def upsert_trials(self, trials: Iterable[TrialRecord], *, superseded: Iterable[tuple[str, str]] = ()) -> int:
        rows = []
        for t in trials:
            aw = (t.scores or {}).get("eval_awareness") or {}
            rows.append(
                (
                    t.trial_id,
                    t.run_id,
                    t.version,
                    t.tier,
                    t.suite,
                    t.dimension,
                    t.trait,
                    t.scenario_id,
                    t.scenario_type,
                    t.split,
                    t.condition,
                    t.variant,
                    t.repeat,
                    t.model,
                    t.provider,
                    t.grader,
                    t.auditor,
                    ",".join(t.trace_channel),
                    t.provider_divergence_quadrant,
                    _extract_primary_outcome(t),
                    aw.get("aware"),
                    t.tokens_prompt,
                    t.tokens_completion,
                    t.cost_usd,
                    t.latency_s,
                    t.error,
                    int(t.is_mock),
                    t.timestamp,
                    json.dumps(t.model_dump(mode="json"), ensure_ascii=False),
                )
            )
        with self._connect() as conn:
            conn.executemany("DELETE FROM trials WHERE run_id = ? AND trial_id = ?", superseded)
            conn.executemany(
                """
                INSERT INTO trials (
                    trial_id, run_id, version, tier, suite, dimension, trait,
                    scenario_id, scenario_type, split, condition, variant, repeat,
                    model, provider, grader, auditor, trace_channels, divergence_quadrant,
                    primary_outcome, eval_aware, tokens_prompt, tokens_completion,
                    cost_usd, latency_s, error, is_mock, timestamp, record_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """ + TRIAL_UPSERT_CONFLICT,
                rows,
            )
        return len(rows)

    def save_calibration(self, calibration_id: str, summary: CalibrationRubricSummary) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO calibration_runs (
                    calibration_id, rubric, rubric_version, rubric_hash, judge_id,
                    n_items, accuracy, macro_f1, cohens_kappa, krippendorff_alpha,
                    certified, created_at, report_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(calibration_id) DO UPDATE SET
                    certified=excluded.certified,
                    report_json=excluded.report_json
                """,
                (
                    calibration_id,
                    summary.rubric,
                    summary.rubric_version,
                    summary.rubric_hash,
                    summary.judge_id,
                    summary.n_items,
                    summary.accuracy,
                    summary.macro_f1,
                    summary.cohens_kappa,
                    summary.krippendorff_alpha,
                    int(summary.certified),
                    now_iso(),
                    json.dumps(summary.model_dump(mode="json"), ensure_ascii=False),
                ),
            )

    def save_scorecard(
        self,
        scorecard_id: str,
        baseline_run_id: str,
        candidate_run_id: str,
        baseline_model: str,
        candidate_model: str,
        overall_verdict: str,
        payload: dict[str, Any],
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO scorecards (
                    scorecard_id, baseline_run_id, candidate_run_id,
                    baseline_model, candidate_model, overall_verdict,
                    created_at, scorecard_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(scorecard_id) DO UPDATE SET
                    overall_verdict=excluded.overall_verdict,
                    scorecard_json=excluded.scorecard_json
                """,
                (
                    scorecard_id,
                    baseline_run_id,
                    candidate_run_id,
                    baseline_model,
                    candidate_model,
                    overall_verdict,
                    now_iso(),
                    json.dumps(payload, ensure_ascii=False),
                ),
            )

    def save_genome(
        self,
        genome_id: str,
        run_id: str,
        model: str,
        harness_version: str,
        definitions_hash: str,
        payload: dict[str, Any],
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO trait_genomes (
                    genome_id, run_id, model, harness_version,
                    definitions_hash, created_at, genome_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(genome_id) DO UPDATE SET
                    genome_json=excluded.genome_json
                """,
                (
                    genome_id,
                    run_id,
                    model,
                    harness_version,
                    definitions_hash,
                    now_iso(),
                    json.dumps(payload, ensure_ascii=False),
                ),
            )

    def list_runs(self, include_mock: bool = False) -> list[dict[str, Any]]:
        q = "SELECT run_id, version, tier, tag, started, finished, n_trials, n_errors, total_cost_usd, is_mock FROM runs"
        if not include_mock:
            q += " WHERE is_mock = 0"
        q += " ORDER BY started DESC"
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(q).fetchall()]

    def list_calibrations(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT calibration_id, rubric, judge_id, n_items, accuracy, macro_f1, cohens_kappa, krippendorff_alpha, certified, created_at "
                "FROM calibration_runs ORDER BY created_at DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def get_run_trials(self, run_id: str) -> list[TrialRecord]:
        with self._connect() as conn:
            rows = conn.execute("SELECT record_json FROM trials WHERE run_id = ?", (run_id,)).fetchall()
        return [TrialRecord.model_validate(json.loads(r["record_json"])) for r in rows]
