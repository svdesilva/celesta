"""Guards for the PyPI release workflow and the version it publishes."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

import yaml

import celesta

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"


def _workflow() -> dict[Any, Any]:
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _triggers(workflow: dict[Any, Any]) -> dict[str, Any]:
    # PyYAML (YAML 1.1) parses the bare key `on` as boolean True.
    triggers = workflow.get("on", workflow.get(True))
    assert isinstance(triggers, dict)
    return triggers


def test_release_runs_only_on_version_tags() -> None:
    triggers = _triggers(_workflow())
    assert set(triggers) == {"push"}
    assert triggers["push"] == {"tags": ["v*"]}


def test_default_token_is_read_only() -> None:
    assert _workflow()["permissions"] == {"contents": "read"}


def test_build_job_builds_sdist_and_wheel_without_oidc() -> None:
    build = _workflow()["jobs"]["build"]
    assert "permissions" not in build
    runs = "\n".join(step.get("run", "") for step in build["steps"])
    assert "uv build" in runs
    assert "GITHUB_REF_NAME" in runs, "tag/version check missing"


def test_publish_job_uses_trusted_publishing() -> None:
    publish = _workflow()["jobs"]["publish"]
    assert publish["needs"] == "build"
    assert publish["environment"]["name"] == "pypi"
    assert publish["permissions"] == {"id-token": "write"}

    uses = [step.get("uses", "") for step in publish["steps"]]
    assert "pypa/gh-action-pypi-publish@release/v1" in uses

    # Trusted publishing means no long-lived API token anywhere in the workflow.
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "secrets." not in text
    assert "password:" not in text


def test_package_version_matches_pyproject() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert celesta.__version__ == pyproject["project"]["version"]
