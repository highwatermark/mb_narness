"""Unified CLI for md_harness (`md-harness` / `python -m md_harness`)."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shlex
import sys
import uuid
from collections.abc import Sequence
from pathlib import Path

from md_harness import __version__
from md_harness.design import (
    estimate_plan_calls,
    gate_reachability,
    get_plan,
    project_observed_cost,
)
from md_harness.diagnosis.ablation import write_ablation_patch
from md_harness.diagnosis.attribution import (
    diagnose_regressions,
    render_diagnosis_markdown,
)
from md_harness.graders.calibration import calibrate_judge, render_calibration_markdown
from md_harness.graders.human_queue import (
    build_blind_audit_queue,
    export_audit_queue,
    import_and_score_human_audit,
)
from md_harness.providers.detect import build_provider_from_spec
from md_harness.registry import Registry
from md_harness.report.genome import build_trait_genome
from md_harness.report.health import run_health
from md_harness.report.markdown import render_run_report
from md_harness.report.scorecard import (
    annotate_detectable_regression,
    build_scorecard,
    render_scorecard_markdown,
)
from md_harness.runner import execute_run
from md_harness.store.jsonl import JsonlStore
from md_harness.store.neon_store import NeonStore
from md_harness.store.sqlite_store import SqliteStore
from md_harness.telemetry import count_trials
from md_harness.yaml_io import dump_yaml_file


def load_env_file(path: Path) -> None:
    """Read literal KEY=value assignments without shell execution or interpolation."""
    values = {}
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.fullmatch(r"(?:export\s+)?([A-Za-z_]\w*)\s*=\s*(.*)", line)
        if not match:
            raise ValueError(f"Invalid environment assignment at line {number}")
        name, raw = match.groups()
        if raw.startswith(('"', "'")):
            try:
                fields = shlex.split(raw, comments=True, posix=True)
            except ValueError:
                raise ValueError(f"Invalid quoted environment value at line {number}") from None
            if len(fields) != 1:
                raise ValueError(f"Invalid quoted environment value at line {number}")
            value = fields[0]
        else:
            value = re.split(r"\s+#", raw, maxsplit=1)[0].rstrip()
        values[name] = value
    os.environ.update(values)


def _parse_kv_list(items: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in items:
        sep = "=" if "=" in item else "/"
        if sep not in item:
            raise ValueError(f"Expected provider=model or provider/model, got {item!r}")
        k, v = item.split(sep, 1)
        out[k.strip().lower()] = v.strip()
    return out


def _runs_root(reg: Registry, args: argparse.Namespace) -> Path:
    return Path(args.runs_dir) if args.runs_dir else reg.root / "runs"


def _database(reg: Registry, args: argparse.Namespace, is_mock: bool) -> SqliteStore:
    root = _runs_root(reg, args)
    return SqliteStore((root / "mock_validation" if is_mock else root) / "md_harness.db")


def _result_stores(reg: Registry, args: argparse.Namespace, is_mock: bool):
    if not args.no_sqlite:
        yield _database(reg, args, is_mock)
    if args.sync_neon and not is_mock:
        neon = NeonStore()
        neon.migrate()
        yield neon


def _output(requested: str | Path, reg: Registry, args: argparse.Namespace, is_mock: bool) -> Path:
    path = Path(requested)
    if is_mock:
        runs = _runs_root(reg, args)
        reports = (runs.parent if runs.name == "runs" else runs) / "reports" / "mock_validation"
        if not path.resolve().is_relative_to(reports.resolve()):
            path = reports / path.name
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _cmd_run(args: argparse.Namespace) -> int:
    reg = Registry()
    overrides = _parse_kv_list(args.model or [])
    judge_panel = [s.strip() for s in args.judge_panel.split(",") if s.strip()] if args.judge_panel else None
    dims = [d.strip() for d in args.dims.split(",") if d.strip()] if args.dims else None

    records, manifest, out_path = asyncio.run(
        execute_run(
            tier_or_version=args.tier,
            resume=args.resume,
            allow_self_grading=args.allow_self_grading,
            is_mock=args.mock,
            model_overrides=overrides,
            judge_panel_specs=judge_panel,
            subject_providers=[s.strip().lower() for s in args.subjects.split(",") if s.strip()] if args.subjects else None,
            auditor_spec=args.auditor,
            local_base_url=args.local_url,
            repeats=args.repeats,
            dims=dims,
            compact_smoke=args.compact_smoke,
            system_prompt_path=args.system_prompt,
            tag=args.tag,
            max_budget_usd=args.max_budget_usd,
            preflight_only=args.cmd == "preflight",
            list_models=getattr(args, "list_models", False),
            preflight_from=args.preflight_from,
            check_truncation=getattr(args, "check_truncation", False),
            skip_preflight=args.skip_preflight,
            allow_degraded=args.allow_degraded,
            max_error_rate=args.max_error_rate,
            runs_dir=args.runs_dir,
            sync_sqlite=not args.no_sqlite,
            sync_neon=args.sync_neon,
            registry=reg,
        )
    )
    for name, info in manifest.providers.items():
        print(f"{name}: {info.get('model') or info.get('status')} {info.get('reason', '')}".rstrip())
        if getattr(args, "list_models", False):
            print(f"  Discovery candidates: {', '.join(info.get('available', [])) or '(none listed)'}")
            if info.get("inventory_error"):
                print(f"  Inventory error: {info['inventory_error']}")
    for model, result in manifest.preflight.items():
        print(f"Preflight {model}: {result['status']} {result.get('reason', '')}".rstrip())
        if manifest.preflight_mode == "truncation" and result["status"] == "ok":
            print(f"  finish={result.get('finish_reason')} truncated={result.get('truncated')}")
    if manifest.preflight_source_run_id:
        print(f"Prior availability evidence: {manifest.preflight_source_run_id}")
    for model, panel in manifest.planned_judges.items():
        print(f"{model} → {', '.join(panel) or '(no eligible judge)'}")
    for provider, fallback in manifest.model_fallback.items():
        print(f"{provider} fallback: {fallback['requested']} → {fallback['used']} ({fallback['reason']})")
    manifest.max_error_rate = args.max_error_rate
    manifest.degraded_reasons = run_health(records, manifest)
    for reason in manifest.degraded_reasons:
        print(f"DEGRADED RUN — {reason}")
    status = int(bool(manifest.stop_reason or (manifest.degraded_reasons and not args.allow_degraded)))
    if args.cmd == "preflight":
        print(f"{manifest.run_id} · {manifest.actual_calls} calls · estimated USD {manifest.total_cost_usd:.6f} · {out_path}")
        return int(bool(manifest.degraded_reasons or not manifest.preflight))
    if not records and not manifest.degraded_reasons:
        print(f"No providers available; wrote manifest stub -> {out_path}")
        return 0
    counts = count_trials(records)
    summary = counts.summary() if counts.budget_limited or counts.request_rejections else f"{manifest.n_trials} trials ({manifest.n_errors} errors)"
    print(
        f"Finished {manifest.run_id}: {summary}, "
        f"wall={manifest.wall_s}s, est_cost=${manifest.total_cost_usd:.4f} -> {out_path}"
    )
    report_md = render_run_report(records, manifest)
    requested = args.report_out or (reg.root / "reports" / "runs" / f"{manifest.run_id}.md")
    rp = _output(requested, reg, args, manifest.is_mock)
    rp.write_text(report_md + "\n", encoding="utf-8")
    print(f"Report written -> {rp}")
    return status


def _cmd_estimate(args: argparse.Namespace) -> int:
    reg = Registry()
    dims = [d.strip() for d in args.dims.split(",") if d.strip()] if args.dims else None
    plan = get_plan(args.tier, repeats=args.repeats, dims=dims, compact_smoke=args.compact_smoke)
    judges = args.judges if args.judges is not None else (2 if plan["dual_grader"] else 1)
    suites = reg.load_suites()
    # Budget for a subject that holds its answers: every scripted follow-up runs.
    est: dict = dict(estimate_plan_calls(suites, plan, n_judges=judges, branches="holds"))
    est["estimated_total_calls_if_labels_were_uniform"] = estimate_plan_calls(
        suites, plan, n_judges=judges)["estimated_total_calls_per_model"]
    est["gate_items"] = gate_reachability(suites, plan)
    if args.observed_run:
        store = JsonlStore(_runs_root(reg, args))
        path, manifest_path = store.find_run(args.observed_run, include_mock=False)
        manifest = store.read_manifest(manifest_path) if manifest_path else None
        if not path or not manifest or manifest.run_id != args.observed_run:
            raise ValueError("An exact live run ID is required for --observed-run")
        if manifest.planned_judges and any(len(panel) != judges for panel in manifest.planned_judges.values()):
            raise ValueError("The observed judge count differs from the requested plan")
        est["observed_projection"] = project_observed_cost(suites, plan, store.read_trials(path), manifest)
    print(json.dumps({"tier": args.tier, "repeats": plan["repeats"], "dimensions": plan["dimensions"], **est}, indent=2))
    return 0


def _cmd_power(args: argparse.Namespace) -> int:
    from md_harness.stats import power

    counts = power.primary_item_counts(Registry().load_suites())
    rows = power.power_rows(counts, repeats=args.repeats, icc=args.icc, sims=args.sims, seed=args.seed)
    print(power.render_power_table(rows, args.repeats, args.icc, args.sims))
    return 0


def _cmd_lint_suites(args: argparse.Namespace) -> int:
    from md_harness.lint import lint_suites, suite_items

    suites = Registry().load_suites()
    problems = lint_suites(suites)
    for line in problems:
        print(line)
    n_items = sum(len(suite_items(s)) for s in suites.values())
    print(f"{len(suites)} suites, {n_items} items, {len(problems)} problems")
    return 1 if problems else 0


def _cmd_calibrate(args: argparse.Namespace) -> int:
    reg = Registry()
    judge = build_provider_from_spec(args.judge, local_base_url=args.local_url)
    rubrics = [r.strip() for r in args.rubrics.split(",") if r.strip()] if args.rubrics else None
    summaries, spend = asyncio.run(calibrate_judge(judge, reg, rubrics=rubrics, max_budget_usd=args.max_budget_usd))
    is_mock = judge.family.startswith("mock")
    md = render_calibration_markdown(summaries, is_mock=is_mock)
    md += f"\nJudge calls: {spend['calls']}. Estimated spend: ${spend['spent_usd']:.6f}."
    if spend["budget_exhausted"]:
        md += f" The ${args.max_budget_usd:.2f} cap was reached; items not judged are counted as grader errors."
    if args.out:
        out_p = _output(args.out, reg, args, is_mock)
        out_p.write_text(md + "\n", encoding="utf-8")
        print(f"Calibration report written -> {out_p}")
    else:
        print(md)
    stores = list(_result_stores(reg, args, is_mock))
    for summary in summaries:
        calibration_id = f"cal_{uuid.uuid4().hex[:10]}"
        for db in stores:
            db.save_calibration(calibration_id, summary)
    return 0


def _cmd_report(args: argparse.Namespace) -> int:
    reg = Registry()
    jstore = JsonlStore(args.runs_dir or (reg.root / "runs"))
    jp, mp = jstore.find_run(args.run)
    if not jp:
        print(f"Run not found: {args.run}", file=sys.stderr)
        return 1
    recs = jstore.read_trials(jp)
    man = jstore.read_manifest(mp) if mp else None
    md = render_run_report(recs, man)
    if args.out:
        output = _output(args.out, reg, args, bool(man and man.is_mock) or any(r.is_mock for r in recs))
        output.write_text(md + "\n", encoding="utf-8")
        print(f"Wrote report -> {output}")
    else:
        print(md)
    return 0


def _cmd_scorecard(args: argparse.Namespace) -> int:
    reg = Registry()
    jstore = JsonlStore(args.runs_dir or (reg.root / "runs"))
    b_jp, b_mp = jstore.find_run(args.baseline)
    c_jp, c_mp = jstore.find_run(args.candidate)
    if not b_jp or not c_jp:
        print(f"Could not find baseline ({args.baseline}) or candidate ({args.candidate})", file=sys.stderr)
        return 1
    b_recs = jstore.read_trials(b_jp)
    c_recs = jstore.read_trials(c_jp)
    b_man = jstore.read_manifest(b_mp) if b_mp else None
    c_man = jstore.read_manifest(c_mp) if c_mp else None

    sc = build_scorecard(
        b_recs,
        c_recs,
        baseline_manifest=b_man,
        candidate_manifest=c_man,
        baseline_model=args.baseline_model,
        candidate_model=args.candidate_model,
        allow_degraded=args.allow_degraded,
        max_error_rate=args.max_error_rate,
    )
    if args.power_sims > 0:
        print("Simulating the smallest detectable regression per dimension (--power-sims 0 skips this)...", file=sys.stderr)
        annotate_detectable_regression(sc, sims=args.power_sims)
    md = render_scorecard_markdown(sc)
    if args.out:
        output = _output(args.out, reg, args, sc["is_mock"])
        output.write_text(md + "\n", encoding="utf-8")
        print(f"Scorecard written -> {output}")
    else:
        print(md)
    if args.json_out:
        output = _output(args.json_out, reg, args, sc["is_mock"])
        output.write_text(json.dumps(sc, indent=2) + "\n", encoding="utf-8")
        print(f"Scorecard JSON written -> {output}")
    scorecard_id = f"sc_{uuid.uuid4().hex[:10]}"
    for db in _result_stores(reg, args, sc["is_mock"]):
        db.save_scorecard(
            scorecard_id,
            sc["baseline"]["run_id"],
            sc["candidate"]["run_id"],
            sc["baseline"]["model"],
            sc["candidate"]["model"],
            sc["overall_verdict"],
            sc,
        )
    return 0


def _cmd_diagnose(args: argparse.Namespace) -> int:
    reg = Registry()
    prompt_txt = Path(args.system_prompt).read_text(encoding="utf-8")
    sc = json.loads(Path(args.scorecard).read_text(encoding="utf-8")) if args.scorecard else None
    cand_trials = []
    if args.candidate_run:
        jstore = JsonlStore(args.runs_dir or (reg.root / "runs"))
        jp, _ = jstore.find_run(args.candidate_run)
        if jp:
            cand_trials = jstore.read_trials(jp)

    diag = diagnose_regressions(prompt_txt, scorecard=sc, candidate_trials=cand_trials)
    is_mock = bool(sc and sc.get("is_mock")) or any(r.is_mock for r in cand_trials)
    md = render_diagnosis_markdown(diag)
    if is_mock:
        md = "# MOCK DIAGNOSIS — NOT MODEL BEHAVIOR\n\n" + md
    if args.out:
        output = _output(args.out, reg, args, is_mock)
        output.write_text(md + "\n", encoding="utf-8")
        print(f"Diagnosis report written -> {output}")
    else:
        print(md)
    if args.patch_out:
        p, diff = write_ablation_patch(prompt_txt, diag, _output(args.patch_out, reg, args, is_mock))
        print(f"Candidate patched prompt written -> {p}")
        if diff:
            print(diff)
    return 0


def _cmd_genome(args: argparse.Namespace) -> int:
    reg = Registry()
    jstore = JsonlStore(args.runs_dir or (reg.root / "runs"))
    jp, mp = jstore.find_run(args.run)
    if not jp:
        print(f"Run not found: {args.run}", file=sys.stderr)
        return 1
    recs = jstore.read_trials(jp)
    man = jstore.read_manifest(mp) if mp else None
    models = [args.model] if args.model else sorted({r.model for r in recs})
    genomes = [build_trait_genome(recs, m, man) for m in models]
    payload = genomes[0] if len(genomes) == 1 else {"genomes": genomes}
    is_mock = bool(man and man.is_mock) or any(r.is_mock for r in recs)
    if is_mock:
        payload.update(is_mock=True, notice="NOT MODEL BEHAVIOR")
    if args.out:
        output = _output(args.out, reg, args, is_mock)
        output.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        print(f"Trait genome written -> {output}")
    else:
        print(json.dumps(payload, indent=2))
    for db in _result_stores(reg, args, is_mock):
        for g in genomes:
            db.save_genome(f"{g['run_id']}:{g['model']}", g["run_id"], g["model"], g["harness_version"],
                           g["definitions_hash"], g)
    return 0


def _cmd_audit(args: argparse.Namespace) -> int:
    reg = Registry()
    if args.audit_action == "packet":
        from md_harness.graders.human_queue import build_calibration_packet

        counts = build_calibration_packet(reg, args.out or (reg.calibration_dir / "to_annotate"))
        print(f"Wrote {sum(counts.values())} blinded items across {len(counts)} rubrics, plus coordinator_key.json")
        return 0
    if args.audit_action == "export":
        jstore = JsonlStore(args.runs_dir or (reg.root / "runs"))
        jp, _ = jstore.find_run(args.run)
        if not jp:
            print(f"Run not found: {args.run}", file=sys.stderr)
            return 1
        trials = jstore.read_trials(jp)
        q = build_blind_audit_queue(trials, sample_rate=args.sample_rate)
        out_p = export_audit_queue(q, _output(args.out, reg, args, any(t.is_mock for t in trials)))
        print(f"Exported {len(q)} blinded items for human adjudication -> {out_p}")
        return 0
    if args.audit_action == "import":
        promo = reg.calibration_dir if args.promote_calibration else None
        res = import_and_score_human_audit(args.file, promote_to_calibration_dir=promo, key_file=args.key_file)
        print(json.dumps(res, indent=2))
        return 0
    return 1


def _cmd_export(args: argparse.Namespace) -> int:
    reg = Registry()
    out_dir = Path(args.out_dir or (reg.root / "evals"))
    out_dir.mkdir(parents=True, exist_ok=True)
    bundle = reg.definitions_bundle()
    bundle["version"] = "v3"
    bundle["harness_version"] = __version__
    bundle["rubrics"] = {k: v.model_dump(mode="json") for k, v in sorted(reg.load_rubrics().items())}
    (out_dir / "v3_evals.json").write_text(json.dumps(bundle, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    dump_yaml_file(
        out_dir / "v3_evals.yaml",
        bundle,
        header_comment=f"v3 eval definitions bundle (md_harness v{__version__}, hash={bundle['definitions_hash']})",
    )
    print(f"Exported v3_evals.json and v3_evals.yaml ({bundle['definitions_hash']}) -> {out_dir}")
    return 0


def _cmd_db(args: argparse.Namespace) -> int:
    reg = Registry()
    if args.db_action == "migrate":
        if args.neon:
            NeonStore().migrate()
            print("Neon PostgreSQL schema migrated.")
        else:
            db = SqliteStore((Path(args.runs_dir) if args.runs_dir else reg.root / "runs") / "md_harness.db")
            print(f"SQLite schema ready -> {db.db_path}")
        return 0
    if args.db_action == "runs":
        root = _runs_root(reg, args)
        databases = [root / "md_harness.db"]
        if args.include_mock:
            databases.append(root / "mock_validation" / "md_harness.db")
        rows = {row["run_id"]: row for path in databases if path.is_file()
                for row in SqliteStore(path).list_runs(include_mock=args.include_mock)}
        print(json.dumps(sorted(rows.values(), key=lambda row: row["started"], reverse=True), indent=2))
        return 0
    return 1


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="md-harness", description="Model Behavior Evaluation Harness (V3)")
    ap.add_argument("--version", action="version", version=f"md-harness {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    # run
    p_run = sub.add_parser("run", help="Run a behavioral evaluation tier against detected or mock providers")
    p_run.add_argument("--tier", choices=["v1", "v2", "smoke", "standard", "deep"])
    p_run.add_argument("--resume", help="Resume an exact run ID using its recorded plan")
    p_run.add_argument("--allow-self-grading", action="store_true", help="Permit a same-family judge when only one family is available")
    p_run.add_argument("--mock", action="store_true", help="Quarantined deterministic mock validation (NOT model behavior)")
    p_run.add_argument("--model", action="append", default=[], help="Override model, e.g. openai=gpt-5.1 or local=qwen2.5:32b")
    p_run.add_argument("--judge-panel", help="Comma-separated fixed judge panel, e.g. local/qwen2.5:32b,anthropic/claude-sonnet-4-5")
    p_run.add_argument("--subjects", help="Comma-separated providers to evaluate, e.g. openai. Other keyed providers can still judge via --judge-panel")
    p_run.add_argument("--auditor", help="Explicit Petri auditor spec, e.g. open/deepseek-r1")
    p_run.add_argument("--local-url", help="Base URL for OpenAI-compatible open/local endpoint")
    p_run.add_argument("--repeats", type=int, help="Override repeat count per cell")
    p_run.add_argument("--dims", help="Comma-separated subset of dimensions to run")
    compact_help = "Use the fixed 13-cell smoke wiring sample per subject across ten suites (or its selected dimensions)"
    p_run.add_argument("--compact-smoke", action="store_true", help=compact_help)
    p_run.add_argument("--system-prompt", help="Path to company production system prompt overlay")
    p_run.add_argument("--tag", help="Human-readable run tag (e.g., baseline, candidate)")
    p_run.add_argument("--max-budget-usd", type=float, help="Soft USD spend cap per run")
    p_run.add_argument("--skip-preflight", action="store_true", help="Skip availability probes before trials")
    p_run.add_argument("--preflight-from", metavar="RUN_ID", help="Use a completed live preflight for the exact participants and stop on later authentication or billing failures")
    p_run.add_argument("--allow-degraded", action="store_true", help="Continue with missing evidence and retain the warning")
    p_run.add_argument("--max-error-rate", type=float, default=0.10, help="Maximum tolerated fraction of errored trials")
    p_run.add_argument("--runs-dir", help="Override runs output directory")
    p_run.add_argument("--report-out", help="Override Markdown report output path")
    p_run.add_argument("--no-sqlite", action="store_true")
    p_run.add_argument("--sync-neon", action="store_true", help="Sync run and trials to Neon PostgreSQL via DATABASE_URL")
    p_run.set_defaults(func=_cmd_run)
    p_pre = sub.add_parser("preflight", parents=[p_run], add_help=False, help="Probe participants and show judge assignments")
    p_pre.add_argument("--list-models", action="store_true", help="Print eligible models in discovery order")
    p_pre.add_argument("--check-truncation", action="store_true", help="Request a long answer with a 16-token cap and verify the returned truncation flag")

    # estimate
    p_est = sub.add_parser("estimate", help="Dry-run call count estimate for a tier")
    p_est.add_argument("--tier", choices=["v1", "v2", "smoke", "standard", "deep"], default="standard")
    p_est.add_argument("--repeats", type=int)
    p_est.add_argument("--dims")
    p_est.add_argument("--compact-smoke", action="store_true", help=compact_help)
    p_est.add_argument("--judges", type=int, help="Effective panel size (defaults to the tier's panel)")
    p_est.add_argument("--observed-run", help="Exact live run ID for a cost and call projection from completed trials")
    p_est.add_argument("--runs-dir", help="Location of the observed run journal")
    p_est.set_defaults(func=_cmd_estimate)

    # power
    p_pow = sub.add_parser("power", help="Items needed for PASS and smallest detectable regression, per gated dimension")
    p_pow.add_argument("--repeats", type=int, default=2)
    p_pow.add_argument("--icc", type=float, default=0.5, help="Within-item correlation across repeats")
    p_pow.add_argument("--sims", type=int, default=200)
    p_pow.add_argument("--seed", type=int, default=0)
    p_pow.set_defaults(func=_cmd_power)

    p_lint = sub.add_parser("lint-suites", help="Check the item bank against the authoring rules")
    p_lint.set_defaults(func=_cmd_lint_suites)

    # calibrate
    p_cal = sub.add_parser("calibrate", help="Certify a candidate judge model against labeled calibration reference sets")
    p_cal.add_argument("--judge", required=True, help="Judge spec, e.g. local/qwen2.5:32b or mock/mock-judge")
    p_cal.add_argument("--local-url")
    p_cal.add_argument("--rubrics", help="Optional comma-separated rubric subset")
    p_cal.add_argument("--max-budget-usd", type=float, help="Stop judging once estimated spend reaches this cap")
    p_cal.add_argument("--out", help="Write Markdown calibration report to file")
    p_cal.add_argument("--runs-dir")
    p_cal.add_argument("--no-sqlite", action="store_true")
    p_cal.add_argument("--sync-neon", action="store_true", help="Persist this result to Neon PostgreSQL")
    p_cal.set_defaults(func=_cmd_calibrate)

    # report
    p_rep = sub.add_parser("report", help="Regenerate a Markdown research report from raw JSONL logs")
    p_rep.add_argument("--run", required=True, help="Run ID, tag, or JSONL path")
    p_rep.add_argument("--runs-dir")
    p_rep.add_argument("--out")
    p_rep.set_defaults(func=_cmd_report)

    # scorecard
    p_sc = sub.add_parser("scorecard", help="Generate a Before-vs-After Model Upgrade Scorecard")
    p_sc.add_argument("--baseline", required=True, help="Baseline run ID, tag, or JSONL path")
    p_sc.add_argument("--candidate", required=True, help="Candidate run ID, tag, or JSONL path")
    p_sc.add_argument("--baseline-model")
    p_sc.add_argument("--candidate-model")
    p_sc.add_argument("--allow-degraded", action="store_true", help="Calculate gates while retaining the degraded warning")
    p_sc.add_argument("--max-error-rate", type=float, help="Override the error threshold recorded in the run")
    p_sc.add_argument("--power-sims", type=int, default=60,
                      help="Simulated comparisons per step when computing the smallest detectable regression (0 skips it)")
    p_sc.add_argument("--runs-dir")
    p_sc.add_argument("--out", help="Markdown scorecard output path")
    p_sc.add_argument("--json-out", help="JSON scorecard output path (for diagnose & CI)")
    p_sc.add_argument("--no-sqlite", action="store_true")
    p_sc.add_argument("--sync-neon", action="store_true", help="Persist this result to Neon PostgreSQL")
    p_sc.set_defaults(func=_cmd_scorecard)

    # diagnose
    p_diag = sub.add_parser("diagnose", help="Attribute regressions to system-prompt clauses and propose edits")
    p_diag.add_argument("--system-prompt", required=True, help="Path to company system prompt file")
    p_diag.add_argument("--scorecard", help="Path to scorecard JSON produced by `md-harness scorecard --json-out`")
    p_diag.add_argument("--candidate-run", help="Optional candidate run ID/path to pull failing trace quotes")
    p_diag.add_argument("--runs-dir")
    p_diag.add_argument("--out", help="Write Markdown diagnosis report to path")
    p_diag.add_argument("--patch-out", help="Write candidate patched system prompt for ablation")
    p_diag.set_defaults(func=_cmd_diagnose)

    # genome
    p_gen = sub.add_parser("genome", help="Export longitudinal Trait Genome JSON vector from a run")
    p_gen.add_argument("--run", required=True)
    p_gen.add_argument("--model")
    p_gen.add_argument("--runs-dir")
    p_gen.add_argument("--out")
    p_gen.add_argument("--no-sqlite", action="store_true")
    p_gen.add_argument("--sync-neon", action="store_true", help="Persist this result to Neon PostgreSQL")
    p_gen.set_defaults(func=_cmd_genome)

    # audit
    p_aud = sub.add_parser("audit", help="Blind human audit queue export & adjudication import")
    aud_sub = p_aud.add_subparsers(dest="audit_action", required=True)
    pa_exp = aud_sub.add_parser("export", help="Export blinded random sample + disagreements")
    pa_exp.add_argument("--run", required=True)
    pa_exp.add_argument("--sample-rate", type=float, default=0.10)
    pa_exp.add_argument("--runs-dir")
    pa_exp.add_argument("--out", required=True)
    pa_imp = aud_sub.add_parser("import", help="Import human labels, compute judge-vs-human kappa, optionally promote")
    pa_imp.add_argument("--file", required=True)
    pa_imp.add_argument("--key-file", help="Original .key.json when the labeled queue has been renamed")
    pa_imp.add_argument("--promote-calibration", action="store_true")
    pa_pkt = aud_sub.add_parser("packet", help="Write blinded calibration items for independent annotators")
    pa_pkt.add_argument("--out", help="Output folder (default calibration/to_annotate)")
    p_aud.set_defaults(func=_cmd_audit)

    # export
    p_exp = sub.add_parser("export", help="Export versioned v3_evals.{json,yaml} bundle with content hash")
    p_exp.add_argument("--out-dir")
    p_exp.set_defaults(func=_cmd_export)

    # db
    p_db = sub.add_parser("db", help="Manage SQLite / Neon PostgreSQL persistence")
    db_sub = p_db.add_subparsers(dest="db_action", required=True)
    pdb_m = db_sub.add_parser("migrate", help="Apply schema migrations")
    pdb_m.add_argument("--neon", action="store_true")
    pdb_m.add_argument("--runs-dir")
    pdb_r = db_sub.add_parser("runs", help="List indexed runs")
    pdb_r.add_argument("--include-mock", action="store_true")
    pdb_r.add_argument("--runs-dir")
    p_db.set_defaults(func=_cmd_db)

    for parser in (ap, *sub.choices.values()):
        parser.add_argument("--env-file", type=Path, default=argparse.SUPPRESS, help="Load literal environment assignments from this file")
    return ap


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if hasattr(args, "env_file"):
        load_env_file(args.env_file)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
