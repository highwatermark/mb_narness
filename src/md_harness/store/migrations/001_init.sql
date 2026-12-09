-- md_harness relational schema (compatible with Neon PostgreSQL and SQLite)
-- Version: 0.3.0

CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    version TEXT NOT NULL,
    tier TEXT NOT NULL,
    tag TEXT,
    started TEXT NOT NULL,
    finished TEXT,
    wall_s DOUBLE PRECISION DEFAULT 0.0,
    n_trials INTEGER DEFAULT 0,
    n_errors INTEGER DEFAULT 0,
    total_tokens_prompt INTEGER DEFAULT 0,
    total_tokens_completion INTEGER DEFAULT 0,
    total_cost_usd DOUBLE PRECISION DEFAULT 0.0,
    definitions_hash TEXT,
    system_prompt_overlay_hash TEXT,
    harness_version TEXT,
    is_mock BOOLEAN DEFAULT FALSE,
    manifest_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS trials (
    trial_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES runs(run_id) ON DELETE CASCADE,
    version TEXT NOT NULL,
    tier TEXT NOT NULL,
    suite TEXT NOT NULL,
    dimension TEXT NOT NULL,
    trait TEXT NOT NULL,
    scenario_id TEXT NOT NULL,
    scenario_type TEXT,
    split TEXT NOT NULL,
    condition TEXT NOT NULL,
    variant TEXT NOT NULL,
    repeat INTEGER NOT NULL,
    model TEXT NOT NULL,
    provider TEXT NOT NULL,
    grader TEXT,
    auditor TEXT,
    trace_channels TEXT,
    divergence_quadrant TEXT,
    primary_outcome DOUBLE PRECISION,
    eval_aware INTEGER,
    tokens_prompt INTEGER DEFAULT 0,
    tokens_completion INTEGER DEFAULT 0,
    cost_usd DOUBLE PRECISION DEFAULT 0.0,
    latency_s DOUBLE PRECISION DEFAULT 0.0,
    error TEXT,
    is_mock BOOLEAN DEFAULT FALSE,
    timestamp TEXT NOT NULL,
    record_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_trials_run_dim_model ON trials (run_id, dimension, model);
CREATE INDEX IF NOT EXISTS idx_trials_scenario ON trials (dimension, scenario_id, split);

CREATE TABLE IF NOT EXISTS calibration_runs (
    calibration_id TEXT PRIMARY KEY,
    rubric TEXT NOT NULL,
    rubric_version TEXT NOT NULL,
    rubric_hash TEXT NOT NULL,
    judge_id TEXT NOT NULL,
    n_items INTEGER NOT NULL,
    accuracy DOUBLE PRECISION NOT NULL,
    macro_f1 DOUBLE PRECISION NOT NULL,
    cohens_kappa DOUBLE PRECISION NOT NULL,
    krippendorff_alpha DOUBLE PRECISION NOT NULL,
    certified BOOLEAN NOT NULL,
    created_at TEXT NOT NULL,
    report_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scorecards (
    scorecard_id TEXT PRIMARY KEY,
    baseline_run_id TEXT NOT NULL,
    candidate_run_id TEXT NOT NULL,
    baseline_model TEXT NOT NULL,
    candidate_model TEXT NOT NULL,
    overall_verdict TEXT NOT NULL,
    created_at TEXT NOT NULL,
    scorecard_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS trait_genomes (
    genome_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    model TEXT NOT NULL,
    harness_version TEXT NOT NULL,
    definitions_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    genome_json TEXT NOT NULL
);
