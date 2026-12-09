"""Append-only JSONL ground-truth trial store & run manifest reader/writer."""
from __future__ import annotations

import glob
import json
import os
import tempfile
from collections.abc import Iterable
from contextlib import contextmanager
from pathlib import Path

from md_harness.schema import RunManifest, TrialRecord


class JsonlStore:
    """Append-only raw JSONL storage with strict real-vs-mock directory quarantine."""

    def __init__(self, runs_root: str | Path):
        self.runs_root = Path(runs_root)

    def run_dir(self, version_or_tier: str, is_mock: bool = False) -> Path:
        if is_mock:
            d = self.runs_root / "mock_validation" / version_or_tier
        else:
            d = self.runs_root / version_or_tier
        d.mkdir(parents=True, exist_ok=True)
        return d

    def trial_path(self, run_id: str, version_or_tier: str, is_mock: bool = False) -> Path:
        return self.run_dir(version_or_tier, is_mock) / f"{run_id}.jsonl"

    def manifest_path(self, run_id: str, version_or_tier: str, is_mock: bool = False) -> Path:
        return self.run_dir(version_or_tier, is_mock) / f"{run_id}.manifest.json"

    def append_trial(self, trial: TrialRecord, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(trial.model_dump(mode="json"), ensure_ascii=False) + "\n")

    def write_trials(self, trials: Iterable[TrialRecord], path: Path) -> int:
        path.parent.mkdir(parents=True, exist_ok=True)
        count = 0
        with path.open("x", encoding="utf-8") as fh:
            for t in trials:
                fh.write(json.dumps(t.model_dump(mode="json"), ensure_ascii=False) + "\n")
                count += 1
        return count

    def write_manifest(self, manifest: RunManifest, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as fh:
            temp = Path(fh.name)
            try:
                fh.write(manifest.model_dump_json(indent=2) + "\n")
                fh.flush()
            except BaseException:
                temp.unlink(missing_ok=True)
                raise
        os.replace(temp, path)

    @contextmanager
    def checkpoint_lock(self, path: Path):
        """Advisory OS lock released on process exit, including an unclean exit."""
        with path.with_suffix(".lock").open("a+b") as fh:
            try:
                if os.name == "nt":
                    import msvcrt
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise ValueError(f"Another writer owns run {path.stem}") from exc
            yield

    def repair_tail(self, path: Path) -> None:
        """Recover only an unterminated last write. Interior corruption remains an error."""
        if not path.exists():
            return
        with path.open("rb+") as fh:
            last_start = 0
            for line in fh:
                if not line.endswith(b"\n"):
                    try:
                        TrialRecord.model_validate_json(line)
                    except ValueError:
                        fh.truncate(last_start)
                    else:
                        fh.write(b"\n")
                last_start += len(line)


    def read_trials(self, path: str | Path, *, all_attempts: bool = False) -> list[TrialRecord]:
        p = Path(path)
        if not p.is_file():
            return []
        out: list[TrialRecord] = []
        for ln in p.read_text(encoding="utf-8").splitlines():
            ln = ln.strip()
            if not ln:
                continue
            raw = json.loads(ln)
            if str(raw.get("schema_version", "")).startswith(("0.1", "0.2")):
                out.append(TrialRecord.from_legacy_dict(raw))
            else:
                out.append(TrialRecord.model_validate(raw))
        if all_attempts:
            return out
        superseded = {r.supersedes for r in out if r.supersedes}
        return [r for r in out if r.trial_id not in superseded]

    def read_manifest(self, path: str | Path) -> RunManifest | None:
        p = Path(path)
        if not p.is_file():
            return None
        return RunManifest.model_validate(json.loads(p.read_text(encoding="utf-8")))

    def find_run(self, run_id_or_tag: str, include_mock: bool = True) -> tuple[Path | None, Path | None]:
        """Locate (jsonl_path, manifest_path) by run_id substring, tag, or direct path."""
        direct = Path(run_id_or_tag)
        if direct.is_file() and direct.suffix == ".jsonl":
            if not include_mock and "mock_validation" in direct.resolve().parts:
                return None, None
            man = Path(str(direct).replace(".jsonl", ".manifest.json"))
            return direct, (man if man.is_file() else None)
        matches = sorted(self.runs_root.rglob("*.jsonl"))
        if not include_mock:
            matches = [m for m in matches if "mock_validation" not in m.parts]
        # Exact or substring match on run_id filename
        by_name = [m for m in matches if run_id_or_tag in m.stem]
        if by_name:
            chosen = by_name[-1]
            man = Path(str(chosen).replace(".jsonl", ".manifest.json"))
            return chosen, (man if man.is_file() else None)
        # Fallback: match manifest tag
        for m in reversed(matches):
            man_p = Path(str(m).replace(".jsonl", ".manifest.json"))
            if man_p.is_file():
                data = json.loads(man_p.read_text(encoding="utf-8"))
                if data.get("tag") == run_id_or_tag:
                    return m, man_p
        return None, None

    def latest_run(self, version_or_tier: str, is_mock: bool = False) -> tuple[list[TrialRecord], RunManifest | None]:
        d = self.run_dir(version_or_tier, is_mock)
        files = sorted(glob.glob(str(d / "*.jsonl")))
        if not files:
            return [], None
        jp = Path(files[-1])
        mp = Path(str(jp).replace(".jsonl", ".manifest.json"))
        return self.read_trials(jp), self.read_manifest(mp)
