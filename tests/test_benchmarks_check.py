"""Tests for the benchmark drift check (`run_benchmarks.py --check`) and its CI job."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
RUNNER_PATH = ROOT / "benchmarks" / "run_benchmarks.py"
RESULTS_PATH = ROOT / "benchmarks" / "results.json"
CI_PATH = ROOT / ".github" / "workflows" / "ci.yml"


@pytest.fixture(scope="module")
def runner() -> ModuleType:
    spec = importlib.util.spec_from_file_location("run_benchmarks", RUNNER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _committed() -> dict[str, Any]:
    data = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def test_identical_results_have_no_drift(runner: ModuleType) -> None:
    assert runner.compare_results(_committed(), _committed()) == []


def test_float_noise_within_tolerance_is_not_drift(runner: ModuleType) -> None:
    actual = _committed()
    actual["calibration_and_pareto"]["calibrated_ece"] += 1e-7
    assert runner.compare_results(_committed(), actual) == []


def test_changed_metric_is_reported_with_both_values(runner: ModuleType) -> None:
    actual = _committed()
    actual["sprt"]["Baseline (p=0.75) avg_n"] = 41.0
    drift = runner.compare_results(_committed(), actual)
    assert drift == ["sprt.Baseline (p=0.75) avg_n: committed 36.5, rerun 41.0"]


def test_missing_and_new_keys_are_drift(runner: ModuleType) -> None:
    actual = _committed()
    del actual["sprt"]["Strong Lift (p=0.91) acc"]
    actual["new_section"] = {"metric": 1.0}
    drift = runner.compare_results(_committed(), actual)
    assert "sprt.Strong Lift (p=0.91) acc: missing from the rerun" in drift
    assert "new_section: new in the rerun, not in results.json" in drift
    assert len(drift) == 2


def test_tolerance_is_configurable(runner: ModuleType) -> None:
    actual = _committed()
    actual["sprt"]["Regression (p=0.62) acc"] = 0.996
    assert runner.compare_results(_committed(), actual, tolerance=0.01) == []
    assert len(runner.compare_results(_committed(), actual, tolerance=1e-5)) == 1


def test_type_change_is_drift(runner: ModuleType) -> None:
    actual = _committed()
    actual["calibration_and_pareto"]["pareto_optimal_count"] = "3"
    assert len(runner.compare_results(_committed(), actual)) == 1


def test_check_passes_on_committed_results_without_writing(
    runner: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    pytest.importorskip("matplotlib")
    assets = ROOT / "docs" / "assets"
    before = {p.name: p.read_bytes() for p in sorted(assets.glob("*.png"))}
    results_before = RESULTS_PATH.read_bytes()

    assert runner.main(["--check"]) == 0
    assert "matches a fresh benchmark run" in capsys.readouterr().out

    assert RESULTS_PATH.read_bytes() == results_before
    assert {p.name: p.read_bytes() for p in sorted(assets.glob("*.png"))} == before


def test_check_fails_and_explains_when_results_drift(
    runner: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    stale = _committed()
    stale["sprt"]["Regression (p=0.62) avg_n"] = 99.9
    fake = tmp_path / "results.json"
    fake.write_text(json.dumps(stale), encoding="utf-8")
    monkeypatch.setattr(runner, "RESULTS_PATH", fake)
    monkeypatch.setattr(runner, "run_all", lambda assets_dir: _committed())

    assert runner.main(["--check"]) == 1
    out = capsys.readouterr().out
    assert "sprt.Regression (p=0.62) avg_n: committed 99.9, rerun 14.4" in out
    assert fake.read_text(encoding="utf-8") == json.dumps(stale)


def test_ci_runs_both_benchmark_checks() -> None:
    workflow = yaml.safe_load(CI_PATH.read_text(encoding="utf-8"))
    job = workflow["jobs"]["benchmarks"]
    runs = "\n".join(step.get("run", "") for step in job["steps"])
    assert "benchmarks/run_benchmarks.py --check" in runs
    assert "benchmarks/build_noisy_dataset.py --check" in runs
    assert '".[plots]"' in runs, "the rerun needs matplotlib for the plots"
