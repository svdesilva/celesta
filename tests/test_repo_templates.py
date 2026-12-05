"""Sanity checks for the GitHub issue forms and pull request template.

GitHub silently falls back to a blank issue when an issue form is malformed, so these
tests catch schema slips (missing keys, duplicate ids, bad field types) before merge.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

GITHUB_DIR = Path(__file__).resolve().parents[1] / ".github"
ISSUE_TEMPLATE_DIR = GITHUB_DIR / "ISSUE_TEMPLATE"
ISSUE_FORMS = ["bug_report.yml", "feature_request.yml"]
FIELD_TYPES = {"markdown", "textarea", "input", "dropdown", "checkboxes"}


def _load(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict), f"{path.name} must be a YAML mapping"
    return data


@pytest.mark.parametrize("form_name", ISSUE_FORMS)
def test_issue_form_schema(form_name: str) -> None:
    form = _load(ISSUE_TEMPLATE_DIR / form_name)

    for key in ("name", "description", "body"):
        assert form.get(key), f"{form_name} is missing top-level '{key}'"

    body = form["body"]
    assert isinstance(body, list) and body
    ids: list[str] = []
    for element in body:
        assert element["type"] in FIELD_TYPES, f"unknown field type {element['type']!r}"
        assert "attributes" in element
        if element["type"] != "markdown":
            assert element["attributes"].get("label"), "non-markdown fields need a label"
            ids.append(element["id"])
        if element["type"] == "dropdown":
            assert element["attributes"].get("options")
    assert len(ids) == len(set(ids)), f"duplicate field ids in {form_name}"
    assert any(e.get("validations", {}).get("required") for e in body if e["type"] != "markdown"), (
        f"{form_name} should require at least one field"
    )


def test_issue_template_config() -> None:
    config = _load(ISSUE_TEMPLATE_DIR / "config.yml")
    assert isinstance(config["blank_issues_enabled"], bool)
    for link in config.get("contact_links", []):
        assert link["url"].startswith("https://")
        assert link["name"] and link["about"]


def test_pull_request_template_sections() -> None:
    text = (GITHUB_DIR / "pull_request_template.md").read_text(encoding="utf-8")
    for heading in ("## What", "## Why", "## How tested"):
        assert heading in text
    assert "Closes #" in text
