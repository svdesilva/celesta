"""Guard the README status badges against drift.

Badges are easy to add and easy to let rot: a renamed workflow file, a bumped
``requires-python`` or a licence change silently leaves the README advertising
something untrue. These tests tie each badge back to its source of truth.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
REPO = "svdesilva/celesta"

# [![alt](image-url)](link-url)
BADGE_RE = re.compile(r"\[!\[(?P<alt>[^\]]+)\]\((?P<img>[^)]+)\)\]\((?P<link>[^)]+)\)")


def _badges() -> dict[str, tuple[str, str]]:
    return {m["alt"]: (m["img"], m["link"]) for m in BADGE_RE.finditer(README)}


@pytest.mark.parametrize("workflow", ["ci.yml", "docs.yml"])
def test_workflow_badges_point_at_existing_workflows(workflow: str) -> None:
    badge_url = f"https://github.com/{REPO}/actions/workflows/{workflow}/badge.svg"
    run_url = f"https://github.com/{REPO}/actions/workflows/{workflow}"
    assert (ROOT / ".github" / "workflows" / workflow).is_file()
    matches = [(img, link) for img, link in _badges().values() if img == badge_url]
    assert matches, f"README has no status badge for {workflow}"
    assert all(link == run_url for _, link in matches), (
        f"{workflow} badge should link to its workflow runs page"
    )


def test_python_badge_matches_requires_python() -> None:
    requires = PYPROJECT["project"]["requires-python"]
    floor = re.fullmatch(r">=\s*(\d+\.\d+)", requires)
    assert floor, f"unexpected requires-python format: {requires!r}"
    version = floor.group(1)
    python = [(alt, img) for alt, (img, _) in _badges().items() if alt.startswith("Python")]
    assert len(python) == 1, "expected exactly one Python version badge"
    alt, img = python[0]
    assert alt == f"Python {version}+"
    assert f"python-{version}%2B" in img


def test_python_badge_matches_classifiers() -> None:
    classifiers = PYPROJECT["project"]["classifiers"]
    minors = sorted(
        (
            c.rsplit(" ", 1)[1]
            for c in classifiers
            if re.fullmatch(r"Programming Language :: Python :: 3\.\d+", c)
        ),
        key=lambda v: tuple(int(x) for x in v.split(".")),
    )
    floor = re.fullmatch(r">=\s*(\d+\.\d+)", PYPROJECT["project"]["requires-python"])
    assert floor
    assert minors and minors[0] == floor.group(1)


def test_license_badge_matches_pyproject() -> None:
    license_text = PYPROJECT["project"]["license"]["text"]
    lic = [(img, link) for alt, (img, link) in _badges().items() if alt.startswith("License")]
    assert len(lic) == 1, "expected exactly one licence badge"
    img, link = lic[0]
    assert f"License-{license_text}-" in img
    assert (ROOT / link).is_file()
    assert license_text in (ROOT / link).read_text(encoding="utf-8")
