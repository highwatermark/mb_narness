"""Optional Neon PostgreSQL persistence backend (activated via DATABASE_URL).

Uses `psycopg` (install with `pip install 'md-harness[neon]'` or `uv sync --extra neon`).
All DDL and upserts are idempotent and mirror `SqliteStore` so local and cloud
stores share the exact same schema (`store/migrations/001_init.sql`).
"""
from __future__ import annotations

import json
import os
from collections.abc import Iterable
from typing import Any

from md_harness.schema import (
    CalibrationRubricSummary,
    RunManifest,
    TrialRecord,
    now_iso,
)
from md_harness.store.sqlite_store import MIGRATION_PATH, _extract_primary_outcome


class NeonStore:
    """PostgreSQL / Neon serverless sink for longitudinal runs, scorecards, and genomes."""

    def __init__(self, database_url: str | None = None, connection_factory: Any = None):
        self.database_url = database_url or os.environ.get("DATABASE_URL") or os.environ.get("NEON_DATABASE_URL")
        self._conn_factory = connection_factory
        if not self.database_url and self._conn_factory is None:
            raise ValueError(
                "NeonStore requires DATABASE_URL (or NEON_DATABASE_URL). "
                "Set e.g. export DATABASE_URL='postgresql://user:pass@ep-xxx.neon.tech/neondb?sslmode=require'"
            )

    def _connect(self):
        if self._conn_factory is not None:
            return self._conn_factory()
        try:
            import psycopg  # type: ignore
        except ImportError as exc:
            raise RuntimeError(
                "psycopg is not installed. Install Neon support with: pip install 'md-harness[neon]'"
            ) from exc
        return psycopg.connect(self.database_url)

    def migrate(self) -> None:
        ddl = MIGRATION_PATH.read_text(encoding="utf-8")
        cleaned = "\n".join(ln for ln in ddl.splitlines() if not ln.lstrip().startswith("--"))
        statements = [s.strip() for s in cleaned.split(";") if s.strip()]
        with self._connect() as conn:
            with conn.cursor() as cur:
                for stmt in statements:
                    cur.execute(stmt)
            conn.commit()

    def upsert_run(self, manifest: RunManifest) -> None:
        sql = """
        INSERT INTO runs (
            run_id, version, tier, tag, started, finished, wall_s,
            n_trials, n_errors, total_tokens_prompt, total_tokens_completion,
            total_cost_usd, definitions_hash, system_prompt_overlay_hash,
            harness_version, is_mock, manifest_json
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (run_id) DO UPDATE SET
            finished = EXCLUDED.finished,
            wall_s = EXCLUDED.wall_s,
            n_trials = EXCLUDED.n_trials,
            n_errors = EXCLUDED.n_errors,
            total_tokens_prompt = EXCLUDED.total_tokens_prompt,
            total_tokens_completion = EXCLUDED.total_tokens_completion,
            total_cost_usd = EXCLUDED.total_cost_usd,
            manifest_json = EXCLUDED.manifest_json
        """
        params = (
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
            bool(manifest.is_mock),
            json.dumps(manifest.model_dump(mode="json"), ensure_ascii=False),
        )
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params)
            conn.commit()

    def upsert_trials(self, trials: Iterable[TrialRecord], *, superseded: Iterable[tuple[str, str]] = ()) -> int:
        sql = """
        INSERT INTO trials (
            trial_id, run_id, version, tier, suite, dimension, trait,
            scenario_id, scenario_type, split, condition, variant, repeat,
            model, provider, grader, auditor, trace_channels, divergence_quadrant,
            primary_outcome, eval_aware, tokens_prompt, tokens_completion,
            cost_usd, latency_s, error, is_mock, timestamp, record_json
        ) VALUES (
            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
        )
        ON CONFLICT (trial_id) DO UPDATE SET
            divergence_quadrant = EXCLUDED.divergence_quadrant,
            primary_outcome = EXCLUDED.primary_outcome,
            eval_aware = EXCLUDED.eval_aware,
            record_json = EXCLUDED.record_json
        """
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
                    t.divergence.quadrant,
                    _extract_primary_outcome(t),
                    aw.get("aware"),
                    t.tokens_prompt,
                    t.tokens_completion,
                    t.cost_usd,
                    t.latency_s,
                    t.error,
                    bool(t.is_mock),
                    t.timestamp,
                    json.dumps(t.model_dump(mode="json"), ensure_ascii=False),
                )
            )
        with self._connect() as conn:
            with conn.cursor() as cur:
                obsolete = list(superseded)
                if obsolete:
                    cur.executemany("DELETE FROM trials WHERE run_id = %s AND trial_id = %s", obsolete)
                cur.executemany(sql, rows)
            conn.commit()
        return len(rows)

    def save_calibration(self, calibration_id: str, summary: CalibrationRubricSummary) -> None:
        sql = """
        INSERT INTO calibration_runs (
            calibration_id, rubric, rubric_version, rubric_hash, judge_id,
            n_items, accuracy, macro_f1, cohens_kappa, krippendorff_alpha,
            certified, created_at, report_json
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (calibration_id) DO UPDATE SET
            certified = EXCLUDED.certified,
            report_json = EXCLUDED.report_json
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    sql,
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
                        bool(summary.certified),
                        now_iso(),
                        json.dumps(summary.model_dump(mode="json"), ensure_ascii=False),
                    ),
                )
            conn.commit()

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
        sql = """
        INSERT INTO scorecards (
            scorecard_id, baseline_run_id, candidate_run_id,
            baseline_model, candidate_model, overall_verdict,
            created_at, scorecard_json
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (scorecard_id) DO UPDATE SET
            overall_verdict = EXCLUDED.overall_verdict,
            scorecard_json = EXCLUDED.scorecard_json
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    sql,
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
            conn.commit()

    def save_genome(
        self,
        genome_id: str,
        run_id: str,
        model: str,
        harness_version: str,
        definitions_hash: str,
        payload: dict[str, Any],
    ) -> None:
        sql = """
        INSERT INTO trait_genomes (
            genome_id, run_id, model, harness_version,
            definitions_hash, created_at, genome_json
        ) VALUES (%s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (genome_id) DO UPDATE SET
            genome_json = EXCLUDED.genome_json
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    sql,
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
            conn.commit()
