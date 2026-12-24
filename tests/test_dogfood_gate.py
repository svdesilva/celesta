"""Tests for the dogfood gate: celesta Gate run on celesta's own example agent in CI."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

from celesta.cli import main

ROOT = Path(__file__).resolve().parents[1]
DOGFOOD = ROOT / "examples" / "dogfood"
WORKFLOW = ROOT / ".github" / "workflows" / "dogfood-gate.yml"


def _load(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def exported(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    exporter = _load(DOGFOOD / "export_results.py", "dogfood_export")
    paths: dict[str, Path] = exporter.export(tmp_path_factory.mktemp("dogfood"))
    return paths


def _gate(baseline: Path, candidate: Path, tmp_path: Path, *extra: str) -> tuple[int, Any]:
    out = tmp_path / "decision.json"
    config = str(DOGFOOD / "celesta.yml")
    code = main(["gate", config, str(baseline), str(candidate), "--json", str(out), *extra])
    return code, json.loads(out.read_text(encoding="utf-8"))


def test_export_is_deterministic(exported: dict[str, Path], tmp_path: Path) -> None:
    exporter = _load(DOGFOOD / "export_results.py", "dogfood_export_again")
    again = exporter.export(tmp_path)
    for key, path in exported.items():
        assert again[key].read_bytes() == path.read_bytes(), key


def test_export_writes_gate_inputs(exported: dict[str, Path]) -> None:
    candidate = [json.loads(line) for line in exported["candidate"].read_text().splitlines()]
    baseline = [json.loads(line) for line in exported["baseline"].read_text().splitlines()]
    assert [r["sample_id"] for r in candidate] == [r["sample_id"] for r in baseline]
    assert all({"latency_ms", "cost_usd"} <= set(r) for r in candidate)
    assert len(json.loads(exported["calibration"].read_text())) == 24


def test_cli_gate_ships_and_agrees_with_the_example(
    exported: dict[str, Path], tmp_path: Path
) -> None:
    code, decision = _gate(
        exported["baseline"],
        exported["candidate"],
        tmp_path,
        "--calibration",
        str(exported["calibration"]),
    )
    assert code == 0
    assert decision["verdict"] == "SHIP"

    # The CLI sees the same results as the in-process example, minus the policy reports
    # (traces are not part of the result files), so every shared check must match.
    example_decision, _ = _load(
        ROOT / "examples" / "end_to_end_ship_gate.py", "e2e"
    ).build_decision()
    expected = {c.name: c.detail for c in example_decision.checks if c.name != "policy_guardrails"}
    assert {c["name"]: c["detail"] for c in decision["checks"]} == expected


def test_swapped_negative_control_does_not_ship(exported: dict[str, Path], tmp_path: Path) -> None:
    code, decision = _gate(exported["candidate"], exported["baseline"], tmp_path)
    assert code == 1
    assert decision["verdict"] in {"HOLD", "ROLLBACK"}


def test_workflow_runs_the_local_action_on_the_dogfood_config() -> None:
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert workflow["permissions"] == {"contents": "read"}
    steps = workflow["jobs"]["dogfood"]["steps"]
    action_inputs = set(yaml.safe_load((ROOT / "action.yml").read_text())["inputs"])
    gate_steps = [s for s in steps if s.get("uses") == "./"]
    assert [s["id"] for s in gate_steps] == ["gate", "control"]
    for step in gate_steps:
        assert set(step["with"]) <= action_inputs
        assert (ROOT / step["with"]["config"]).is_file()
    assert "fail-on-hold" not in gate_steps[0]["with"]  # the real run must SHIP to pass
    assert gate_steps[1]["with"]["fail-on-hold"] == "false"
    assert any("export_results.py" in s.get("run", "") for s in steps)
    for step in steps:
        assert "${{" not in step.get("run", ""), step.get("name")
