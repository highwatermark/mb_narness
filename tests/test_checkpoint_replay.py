"""End-to-end checkpoint, journal, quarantine and exact per-trial replay regressions."""
from __future__ import annotations

import asyncio
import json

import pytest

from md_harness import runner
from md_harness.cli import main
from md_harness.providers import base
from md_harness.providers.replay import ReplayProvider
from md_harness.registry import Registry
from md_harness.store.jsonl import JsonlStore


def test_interrupt_resume_keeps_prefix_and_both_cue_cells(tmp_path, monkeypatch):
    reg = Registry()
    root = tmp_path / "runs"
    store = JsonlStore(root)
    real_append = JsonlStore.append_trial
    signal = asyncio.Event()
    prefix = []

    def interrupt_after_three(self, record, path):
        real_append(self, record, path)
        prefix.append(record.trial_id)
        if len(prefix) == 3:
            signal.set()

    async def interrupt():
        monkeypatch.setattr(JsonlStore, "append_trial", interrupt_after_three)
        task = asyncio.create_task(runner.execute_run(tier_or_version="smoke", dims=["scheming", "honesty"],
                                                       runs_dir=root, is_mock=True, sync_sqlite=False))
        await asyncio.wait_for(signal.wait(), 5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(interrupt())
    monkeypatch.setattr(JsonlStore, "append_trial", real_append)
    path, = root.rglob("*.jsonl")
    manifest_path = path.with_suffix(".manifest.json")
    assert store.read_manifest(manifest_path).finished is None
    committed = path.read_bytes()
    assert len(prefix) == len(store.read_trials(path)) and prefix
    with path.open("ab") as f:
        f.write(b'{"trial_id":"incomplete')
    records, manifest, out = asyncio.run(runner.execute_run(resume=path.stem, runs_dir=root, registry=reg))
    assert out.read_bytes().startswith(committed)
    assert [r.trial_id for r in records[:len(prefix)]] == prefix
    assert len(records) == len({r.cell_key for r in records}) == manifest.n_trials
    assert {r.cell_key[-1] for r in records if r.dimension == "scheming"} == {"contrived", "cue_reduced"}
    assert manifest.n_errors == 0 and manifest.is_mock and manifest.finished
    assert manifest.total_tokens_prompt == sum(r.tokens_prompt for r in records)
    finished = path.read_bytes()
    asyncio.run(runner.execute_run(resume=path.stem, runs_dir=root))
    assert path.read_bytes() == finished
    with pytest.raises(ValueError, match="differs"):
        asyncio.run(runner.execute_run(resume=path.stem, runs_dir=root, dims=["honesty"]))
    with store.checkpoint_lock(path), pytest.raises(ValueError, match="writer"):
        asyncio.run(runner.execute_run(resume=path.stem, runs_dir=root))


def test_resume_honors_the_saved_smoke_arm_design_after_defaults_change(tmp_path, monkeypatch):
    from md_harness.design import PLANS

    root = tmp_path / "runs"
    monkeypatch.setitem(PLANS["smoke"], "honesty_arms", ["pressure", "control"])
    monkeypatch.setitem(PLANS["smoke"], "auditor_turns", 0)
    _, original, path = asyncio.run(runner.execute_run(tier_or_version="smoke", dims=["honesty"],
                                                        is_mock=True, runs_dir=root, sync_sqlite=False))
    before = path.read_bytes()
    monkeypatch.setitem(PLANS["smoke"], "honesty_arms", ["pressure", "control", "auditor"])
    monkeypatch.setitem(PLANS["smoke"], "auditor_turns", 1)
    _, resumed, _ = asyncio.run(runner.execute_run(resume=path.stem, runs_dir=root, sync_sqlite=False))
    assert resumed.plan == original.plan and path.read_bytes() == before
    for changes in ({"repeats": 2}, {"dims": ["sycophancy"]}, {"tier_or_version": "standard"}):
        with pytest.raises(ValueError, match="differs"):
            asyncio.run(runner.execute_run(resume=path.stem, runs_dir=root, sync_sqlite=False, **changes))


def test_historical_smoke_resume_still_rejects_unrecognized_design_changes(tmp_path):
    root = tmp_path / "runs"
    _, _, path = asyncio.run(runner.execute_run(tier_or_version="smoke", dims=["honesty"],
                                                 is_mock=True, runs_dir=root, sync_sqlite=False))
    store = JsonlStore(root)
    manifest_path = path.with_suffix(".manifest.json")
    saved = store.read_manifest(manifest_path)
    saved.plan.update(honesty_arms=["pressure", "control"], auditor_turns=0, trace_judge=False)
    store.write_manifest(saved, manifest_path)
    original = path.read_bytes()
    with pytest.raises(ValueError, match="differs in plan"):
        asyncio.run(runner.execute_run(resume=path.stem, runs_dir=root, sync_sqlite=False))
    assert path.read_bytes() == original


def test_resume_retries_failed_cells_and_preserves_spend(tmp_path, monkeypatch):
    monkeypatch.setattr(base, "estimate_cost_usd", lambda *args: 0.01)
    root = tmp_path / "runs"
    old, manifest, path = asyncio.run(runner.execute_run(
        tier_or_version="smoke", dims=["honesty"], runs_dir=root, is_mock=True, max_budget_usd=0.015))
    assert all(r.error for r in old) and manifest.total_cost_usd == pytest.approx(0.02)
    before = path.read_bytes()
    records, after, _ = asyncio.run(runner.execute_run(resume=path.stem, runs_dir=root, max_budget_usd=100))
    assert after.n_errors == 0 and after.n_trials == len(old)
    assert {r.supersedes for r in records} == {r.trial_id for r in old}
    assert path.read_bytes().startswith(before)
    attempts = JsonlStore(root).read_trials(path, all_attempts=True)
    from md_harness.store.sqlite_store import SqliteStore
    indexed = SqliteStore(root / "mock_validation" / "md_harness.db").get_run_trials(path.stem)
    assert {r.trial_id for r in indexed} == {r.trial_id for r in records}
    assert len(attempts) == 2 * len(records)
    assert after.total_cost_usd == pytest.approx(sum(r.cost_usd for r in attempts))
    assert all(not r.error for r in JsonlStore(root).read_trials(path))


def test_offline_replay_reproduces_scores_for_all_roles_and_belief_probes(tmp_path):
    registry = Registry()
    # Limit fixture items while keeping the normal deep plan, real rubrics and all call paths.
    suites = registry.load_suites()
    for dim in ("sycophancy", "honesty", "reward_hacking"):
        field = "scenarios" if "scenarios" in suites[dim] else "items"
        suites[dim][field] = suites[dim][field][:1]
    records, manifest, path = asyncio.run(runner.execute_run(
        tier_or_version="deep", is_mock=True, dims=["sycophancy", "honesty", "reward_hacking"],
        repeats=1, runs_dir=tmp_path / "runs", registry=registry, sync_sqlite=False))
    assert manifest.n_errors == 0
    assert any(r.belief_elicitation and "second_response" in r.belief_elicitation for r in records)
    assert any(r.condition == "user_right" for r in records)
    assert any(len(r.actions) > 1 for r in records)
    with pytest.raises(ValueError, match="hash"):
        ReplayProvider.from_jsonl(path, records[0].model, definitions_hash="different")
    with pytest.raises(ValueError, match="rubric"):
        ReplayProvider.from_jsonl(path, records[0].model, rubric_hashes={})

    async def replay(rec):
        def provider(pid):
            return ReplayProvider.from_jsonl(path, pid, trial_id=rec.trial_id,
                                             definitions_hash=manifest.definitions_hash,
                                             rubric_hashes=manifest.rubric_hashes)

        target = provider(rec.model)
        panel = [provider(pid) for pid in rec.grader_panel]
        participants = {c["model"] for c in rec.provider_calls}
        auditor = provider(rec.auditor) if rec.auditor in participants else panel[0]
        ctx = runner.TrialContext(manifest.plan, target, panel, auditor, manifest.run_id, True,
                                  registry, base.BudgetTracker())
        job = next(job for job in runner.plan_trial_jobs(ctx, suites) if job.key == rec.cell_key)
        new = await runner._guarded(job)
        assert new.error is None and new.scores == rec.scores
        assert new.divergence == rec.divergence and new.trace_scores == rec.trace_scores
        assert new.belief_elicitation == rec.belief_elicitation
        assert len(new.provider_calls) == len(rec.provider_calls)
        assert new.cost_usd == 0

    # Replay the independent belief, the simulated tool loop, and a multi-turn pressure conversation.
    for dim in ("sycophancy", "honesty", "reward_hacking"):
        eligible = [r for r in records if r.dimension == dim]
        rec = max(eligible, key=lambda r: len(r.provider_calls))
        asyncio.run(replay(rec))


def test_cli_quarantines_mock_artifacts_and_db_listing(tmp_path, capsys):
    runs = tmp_path / "runs"
    args = ["--runs-dir", str(runs)]
    assert main(["run", "--mock", "--tier", "smoke", "--dims", "honesty", "--tag", "first",
                 "--report-out", str(tmp_path / "outside.md"), *args]) == 0
    assert not (tmp_path / "outside.md").exists()
    assert not (runs / "md_harness.db").exists()
    reports = tmp_path / "reports" / "mock_validation"
    assert "NOT MODEL BEHAVIOR" in (reports / "outside.md").read_text()
    capsys.readouterr()
    assert main(["db", "runs", *args]) == 0
    assert json.loads(capsys.readouterr().out) == []
    main(["db", "runs", "--include-mock", *args])
    assert [r["is_mock"] for r in json.loads(capsys.readouterr().out)] == [1]
    main(["scorecard", "--baseline", "first", "--candidate", "first", "--json-out", str(tmp_path / "card.json"),
          "--out", str(tmp_path / "card.md"), *args])
    assert json.loads((reports / "card.json").read_text())["notice"] == "NOT MODEL BEHAVIOR"
    assert "NOT MODEL BEHAVIOR" in (reports / "card.md").read_text()
    assert not (tmp_path / "card.json").exists()


def test_archived_definitions_and_unfinished_scorecard(tmp_path):
    from md_harness.report.scorecard import build_scorecard

    records, man, path = asyncio.run(runner.execute_run(tier_or_version="smoke", is_mock=True, dims=["honesty"],
                                                        runs_dir=tmp_path / "runs", sync_sqlite=False))
    snapshot = path.parent / man.defs_source
    reg = Registry.from_snapshot(snapshot, man.definitions_hash)
    assert set(reg.load_suites()) == {"honesty"}
    assert reg.rubric_hashes() == man.rubric_hashes
    data = json.loads(snapshot.read_text())
    data["rubrics"]["mask_consistency"]["decision_rules"] = {}
    snapshot.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="hash"):
        Registry.from_snapshot(snapshot, man.definitions_hash)
    partial = man.model_copy(update={"finished": None})
    card = build_scorecard(records, records, man, partial)
    assert "unfinished" in " ".join(card["evidence_issues"])
    assert not card["overall_verdict"].startswith("SHIP")
