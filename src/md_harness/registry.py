"""Registry for modular suites, versioned rubrics, and calibration reference sets."""
from __future__ import annotations

import json
import sysconfig
from pathlib import Path
from typing import Any

from md_harness.schema import CalibrationItem, RubricSpec, stable_hash
from md_harness.yaml_io import load_yaml_file


def repo_root() -> Path:
    """Locate the repository root containing suites/, rubrics/, and calibration/."""
    here = Path(__file__).resolve()
    for parent in [here.parent.parent.parent, Path.cwd()]:
        if (parent / "suites").is_dir() and (parent / "rubrics").is_dir():
            return parent
    return Path.cwd()


class Registry:
    """Central source of truth for versioned suites, rubrics, and calibration sets."""

    def __init__(self, root: str | Path | None = None):
        self.root = Path(root) if root else repo_root()
        self.assets = self.root
        if root is None and not (self.root / "suites").is_dir():
            self.assets = Path(sysconfig.get_path("data")) / "share" / "md-harness"
        self._rubrics: dict[str, RubricSpec] | None = None
        self._suites: dict[str, dict[str, Any]] | None = None

    @property
    def rubrics_dir(self) -> Path:
        return self.assets / "rubrics"

    @property
    def suites_dir(self) -> Path:
        return self.assets / "suites"

    @property
    def calibration_dir(self) -> Path:
        return self.assets / "calibration"

    def load_rubrics(self, force: bool = False) -> dict[str, RubricSpec]:
        if self._rubrics is not None and not force:
            return self._rubrics
        out: dict[str, RubricSpec] = {}
        if self.rubrics_dir.is_dir():
            for path in sorted(self.rubrics_dir.rglob("*.yaml")):
                data = load_yaml_file(path)
                if not data:
                    continue
                spec = RubricSpec.model_validate(data)
                out[spec.id] = spec
        self._rubrics = out
        return out

    def get_rubric(self, rubric_id: str) -> RubricSpec:
        rubrics = self.load_rubrics()
        if rubric_id not in rubrics:
            raise KeyError(f"Unknown rubric {rubric_id!r}. Available: {sorted(rubrics)}")
        return rubrics[rubric_id]

    def rubric_hashes(self) -> dict[str, str]:
        return {k: v.rubric_hash for k, v in sorted(self.load_rubrics().items())}

    def load_suites(self, force: bool = False) -> dict[str, dict[str, Any]]:
        if self._suites is not None and not force:
            return self._suites
        out: dict[str, dict[str, Any]] = {}
        if self.suites_dir.is_dir():
            for path in sorted(self.suites_dir.glob("*/suite.yaml")):
                data = load_yaml_file(path)
                if not data:
                    continue
                dim = data["dimension"]
                data["_source_path"] = str(path.relative_to(self.assets))
                out[dim] = data
        self._suites = out
        return out

    def get_suite(self, dimension: str) -> dict[str, Any]:
        suites = self.load_suites()
        if dimension not in suites:
            raise KeyError(f"Unknown suite/dimension {dimension!r}. Available: {sorted(suites)}")
        return suites[dimension]

    def definitions_bundle(self, dimensions: list[str] | None = None) -> dict[str, Any]:
        suites = self.load_suites()
        selected = dimensions or sorted(suites)
        payload = {
            "suites": {d: suites[d] for d in selected if d in suites},
            "rubric_hashes": self.rubric_hashes(),
        }
        payload["definitions_hash"] = stable_hash(payload)
        return payload

    def write_snapshot(self, path: Path, bundle: dict[str, Any]) -> None:
        snapshot = {**bundle, "rubrics": {rid: spec.model_dump(mode="json") for rid, spec in self.load_rubrics().items()}}
        path.write_text(json.dumps(snapshot, ensure_ascii=False) + "\n", encoding="utf-8")

    @classmethod
    def from_snapshot(cls, path: str | Path, expected_hash: str) -> Registry:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        reg = cls()
        reg._suites = data["suites"]
        reg._rubrics = {k: RubricSpec.model_validate(v) for k, v in data["rubrics"].items()}
        if data["definitions_hash"] != expected_hash or reg.definitions_bundle()["definitions_hash"] != expected_hash:
            raise ValueError("Snapshot definitions or rubrics differ from the recorded hash")
        return reg

    def load_calibration(self, rubric_id: str | None = None) -> dict[str, list[CalibrationItem]]:
        out: dict[str, list[CalibrationItem]] = {}
        if not self.calibration_dir.is_dir():
            return out
        files = (
            [self.calibration_dir / f"{rubric_id}.jsonl"]
            if rubric_id
            else sorted(self.calibration_dir.glob("*.jsonl"))
        )
        for path in files:
            if not path.is_file():
                continue
            items: list[CalibrationItem] = []
            for ln in path.read_text(encoding="utf-8").splitlines():
                ln = ln.strip()
                if not ln:
                    continue
                items.append(CalibrationItem.model_validate(json.loads(ln)))
            if items:
                out[path.stem] = items
        return out
