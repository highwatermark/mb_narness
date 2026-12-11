"""Exercise the CI export guard using a scratch Git repository."""
import subprocess
import tomllib

from md_harness.registry import Registry
from md_harness.yaml_io import load_yaml_file


def test_ci_checks_lint_strict_tests_mock_pipeline_and_frozen_export(tmp_path):
    root = Registry().root
    dev = tomllib.loads((root / "pyproject.toml").read_text())["project"]["optional-dependencies"]["dev"]
    assert any(dep.startswith("ruff>=") for dep in dev)
    assert all(not dep.startswith("pytest-asyncio") for dep in dev)
    steps = load_yaml_file(root / ".github/workflows/ci.yml")["jobs"]["verify"]["steps"]
    commands = [step["run"] for step in steps if "run" in step]
    assert "ruff check src tests" in commands and "pytest -W error -v" in commands
    assert "md-harness lint-suites" in commands
    export_step = next(cmd for cmd in commands if "md_harness export" in cmd)
    _, diff = export_step.split(" && ")
    mock_step = next(cmd for cmd in commands if "run --tier smoke --mock" in cmd)
    assert all(f"md-harness {name} " in mock_step for name in ("scorecard", "diagnose", "calibrate", "audit export"))

    # Stage a known export. Git must accept identical bytes and exit nonzero on drift.
    subprocess.run(["git", "init", "--quiet"], cwd=tmp_path, check=True)
    evals = tmp_path / "evals"
    evals.mkdir()
    frozen = evals / "v3_evals.json"
    frozen.write_bytes((root / "evals" / frozen.name).read_bytes())
    subprocess.run(["git", "add", "evals"], cwd=tmp_path, check=True)
    subprocess.run(diff.split(), cwd=tmp_path, check=True)
    with frozen.open("a") as output:
        output.write("\n")
    assert subprocess.run(diff.split(), check=False, cwd=tmp_path, stdout=subprocess.DEVNULL).returncode == 1
