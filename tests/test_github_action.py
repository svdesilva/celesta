"""Tests for the composite GitHub Action in `action.yml`.

The gate step's shell script is run as GitHub would run it (`bash -eo pipefail`), with the
installed `celesta` on PATH and fake `GITHUB_OUTPUT` / `GITHUB_STEP_SUMMARY` files.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
ACTION = ROOT / "action.yml"
EXAMPLE = ROOT / "examples" / "gate"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")


def _action() -> dict[str, Any]:
    data = yaml.safe_load(ACTION.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _step(step_id: str) -> dict[str, Any]:
    for step in _action()["runs"]["steps"]:
        if step.get("id") == step_id:
            assert isinstance(step, dict)
            return step
    raise AssertionError(f"no step with id {step_id!r}")


def _read_outputs(path: Path) -> dict[str, str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if "=" in line)


def _run_gate(tmp_path: Path, **inputs: str) -> tuple[subprocess.CompletedProcess[str], Path]:
    """Run the gate step with action-input defaults overridden by ``inputs``."""
    defaults = {name: str(spec.get("default", "")) for name, spec in _action()["inputs"].items()}
    values = {**defaults, **inputs}
    step = _step("gate")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GITHUB_")}
    for var, expr in step["env"].items():
        match = re.fullmatch(r"\$\{\{ inputs\.([\w-]+) \}\}", expr)
        assert match, f"{var} must map to a single input"
        env[var] = values[match.group(1)]
    summary = tmp_path / "summary.md"
    env.update(
        PATH=f"{Path(sys.executable).parent}{os.pathsep}{env.get('PATH', '')}",
        RUNNER_TEMP=str(tmp_path / "runner"),
        GITHUB_OUTPUT=str(tmp_path / "output.txt"),
        GITHUB_STEP_SUMMARY=str(summary),
    )
    (tmp_path / "runner").mkdir()
    (tmp_path / "output.txt").touch()
    script = tmp_path / "gate.sh"
    script.write_text(step["run"], encoding="utf-8")
    proc = subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", str(script)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return proc, summary


def _example(**extra: str) -> dict[str, str]:
    return {
        "config": str(EXAMPLE / "celesta.yml"),
        "baseline": str(EXAMPLE / "baseline.jsonl"),
        "candidate": str(EXAMPLE / "candidate.jsonl"),
        **extra,
    }


def _holding_candidate(tmp_path: Path) -> Path:
    rows = [json.loads(line) for line in (EXAMPLE / "baseline.jsonl").read_text().splitlines()]
    path = tmp_path / "worse.jsonl"
    path.write_text(
        "".join(json.dumps({**r, "score": round(r["score"] * 0.5, 4)}) + "\n" for r in rows),
        encoding="utf-8",
    )
    return path


def test_action_is_composite_and_declares_its_interface() -> None:
    action = _action()
    assert action["runs"]["using"] == "composite"
    assert {"config", "baseline", "candidate"} <= {
        name for name, spec in action["inputs"].items() if spec.get("required")
    }
    assert set(action["outputs"]) == {"verdict", "exit-code", "memo-path", "json-path"}
    for spec in action["outputs"].values():
        assert spec["value"].startswith("${{ steps.gate.outputs.")


def test_run_scripts_never_interpolate_expressions() -> None:
    # Inputs reach the shell only through env vars, so a crafted path cannot inject commands.
    for step in _action()["runs"]["steps"]:
        if "run" in step:
            assert "${{" not in step["run"], step.get("name")
            assert step["shell"] == "bash"


def test_every_input_is_used() -> None:
    text = ACTION.read_text(encoding="utf-8")
    for name in _action()["inputs"]:
        assert re.search(rf"inputs\.{re.escape(name)}(?![\w-])", text), name


def test_ship_writes_outputs_and_summary(tmp_path: Path) -> None:
    proc, summary = _run_gate(tmp_path, **_example())
    assert proc.returncode == 0, proc.stderr
    outputs = _read_outputs(tmp_path / "output.txt")
    assert outputs["verdict"] == "SHIP"
    assert outputs["exit-code"] == "0"
    memo = Path(outputs["memo-path"]).read_text(encoding="utf-8")
    assert "summarizer-v2" in memo
    assert summary.read_text(encoding="utf-8") == memo
    assert json.loads(Path(outputs["json-path"]).read_text())["verdict"] == "SHIP"


def test_hold_fails_the_step_but_still_writes_the_memo(tmp_path: Path) -> None:
    proc, summary = _run_gate(tmp_path, **_example(candidate=str(_holding_candidate(tmp_path))))
    assert proc.returncode == 1
    outputs = _read_outputs(tmp_path / "output.txt")
    assert outputs["verdict"] in {"HOLD", "ROLLBACK"}
    assert outputs["exit-code"] == "1"
    assert summary.read_text(encoding="utf-8").strip()
    assert "::error title=celesta gate::verdict is" in proc.stdout


def test_fail_on_hold_false_warns_instead(tmp_path: Path) -> None:
    proc, _ = _run_gate(
        tmp_path,
        **_example(candidate=str(_holding_candidate(tmp_path)), **{"fail-on-hold": "false"}),
    )
    assert proc.returncode == 0
    assert "::warning title=celesta gate::" in proc.stdout


def test_summary_false_leaves_job_summary_alone(tmp_path: Path) -> None:
    proc, summary = _run_gate(tmp_path, **_example(summary="false"))
    assert proc.returncode == 0, proc.stderr
    assert not summary.exists()


def test_release_input_overrides_config(tmp_path: Path) -> None:
    proc, summary = _run_gate(tmp_path, **_example(release="summarizer-v3-rc1"))
    assert proc.returncode == 0, proc.stderr
    assert "summarizer-v3-rc1" in summary.read_text(encoding="utf-8")


def test_invalid_input_fails_without_a_verdict(tmp_path: Path) -> None:
    proc, summary = _run_gate(tmp_path, **_example(baseline=str(tmp_path / "missing.jsonl")))
    assert proc.returncode == 2
    outputs = _read_outputs(tmp_path / "output.txt")
    assert outputs == {"exit-code": "2"}
    assert not summary.exists()
    assert "::error title=celesta gate::invalid input" in proc.stdout


def test_comment_step_is_opt_in_and_runs_after_a_hold() -> None:
    inputs = _action()["inputs"]
    assert inputs["comment"]["default"] == "false"
    assert inputs["github-token"]["default"] == "${{ github.token }}"
    condition = _step("comment")["if"]
    # always(): post the memo even when the gate step failed on HOLD or ROLLBACK;
    # the verdict check skips it on invalid input, where there is no memo.
    assert "always()" in condition
    assert "inputs.comment == 'true'" in condition
    assert "steps.gate.outputs.verdict != ''" in condition


def test_comment_step_skips_outside_pull_requests(tmp_path: Path) -> None:
    proc, _ = _run_gate(tmp_path, **_example())
    assert proc.returncode == 0, proc.stderr
    memo = _read_outputs(tmp_path / "output.txt")["memo-path"]
    script = tmp_path / "comment.sh"
    script.write_text(_step("comment")["run"], encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GITHUB_")}
    env.update(
        PATH=f"{Path(sys.executable).parent}{os.pathsep}{env.get('PATH', '')}",
        GITHUB_REPOSITORY="octo/demo",
        CELESTA_GITHUB_TOKEN="dummy",
        CELESTA_PR_NUMBER="",
        CELESTA_MEMO=memo,
    )
    proc = subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", str(script)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "not a pull request event" in proc.stdout
