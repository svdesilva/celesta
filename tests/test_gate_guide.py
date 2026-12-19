"""Keep docs/gate-guide.md runnable: its config, workflow and Python snippets must stay valid."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from celesta import GateConfig
from celesta.cli import load_gate_results, main

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "docs" / "gate-guide.md"
ACTION = ROOT / "action.yml"


def _blocks(lang: str) -> list[str]:
    pattern = re.compile(rf"^```{lang}\n(.*?)^```$", re.DOTALL | re.MULTILINE)
    return pattern.findall(GUIDE.read_text(encoding="utf-8"))


def _workflows() -> list[dict[str, Any]]:
    docs = [yaml.safe_load(block) for block in _blocks("yaml")]
    return [d for d in docs if isinstance(d, dict) and "jobs" in d]


def _action_steps(workflow: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        step
        for job in workflow["jobs"].values()
        for step in job["steps"]
        if str(step.get("uses", "")).startswith("svdesilva/celesta@")
    ]


def test_guide_is_in_nav_and_linked() -> None:
    nav = yaml.safe_load(
        re.sub(r"!!python/name:\S+", "''", (ROOT / "mkdocs.yml").read_text(encoding="utf-8"))
    )["nav"]
    assert {"Adopting the Gate": "gate-guide.md"} in nav
    assert "(gate-guide.md)" in (ROOT / "docs" / "github-action.md").read_text(encoding="utf-8")


def test_config_snippet_is_a_valid_gate_config() -> None:
    configs = [
        yaml.safe_load(block)
        for block in _blocks("yaml")
        if "jobs" not in (yaml.safe_load(block) or {})
        and "thresholds" in (yaml.safe_load(block) or {})
    ]
    assert configs, "the guide should show a celesta.yml"
    for raw in configs:
        GateConfig.model_validate(raw)


def test_workflow_uses_only_real_action_inputs() -> None:
    inputs = yaml.safe_load(ACTION.read_text(encoding="utf-8"))["inputs"]
    required = {name for name, spec in inputs.items() if spec.get("required")}
    workflows = _workflows()
    assert workflows, "the guide should show a full workflow"
    steps = [step for wf in workflows for step in _action_steps(wf)]
    assert steps, "the workflow should use the celesta action"
    for step in steps:
        given = set(step["with"])
        assert given <= set(inputs), f"unknown action inputs: {given - set(inputs)}"
        assert required <= given, f"missing required inputs: {required - given}"
        for value in step["with"].values():
            assert isinstance(value, str), "action inputs should be quoted strings"


def test_workflow_grants_comment_permission_when_commenting() -> None:
    for workflow in _workflows():
        if any(step["with"].get("comment") == "true" for step in _action_steps(workflow)):
            assert workflow["permissions"]["pull-requests"] == "write"
        # `on:` parses as the YAML boolean True.
        assert workflow[True] == "pull_request"


def test_python_snippet_writes_results_the_gate_accepts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (snippet,) = _blocks("python")
    monkeypatch.chdir(tmp_path)
    exec(compile(snippet, f"{GUIDE}:python", "exec"), {"__name__": "gate_guide_snippet"})

    results = tmp_path / "evals" / "candidate.jsonl"
    records = load_gate_results(results)
    assert [r.sample_id for r in records] == ["ticket-001", "ticket-002"]

    config = tmp_path / "celesta.yml"
    config.write_text("release: guide\n", encoding="utf-8")
    # Valid input reaches a verdict (0 SHIP or 1 HOLD/ROLLBACK), never exit 2.
    code = main(["gate", str(config), str(results), str(results), "--json", "-"])
    assert code in (0, 1)
    assert '"verdict"' in capsys.readouterr().out
