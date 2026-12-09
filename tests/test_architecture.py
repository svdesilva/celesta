"""Guards for the architecture decisions recorded in ``docs/adr/``."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "celesta"
SCORING_MODULES = ["rubrics", "calibration", "policies", "traces"]


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
    return found


@pytest.mark.parametrize("module", SCORING_MODULES)
def test_scoring_modules_do_not_depend_on_gates(module: str) -> None:
    """ADR 0001: scoring produces evidence; only ``celesta.gates`` decides."""
    imports = _imported_modules(SRC / f"{module}.py")
    assert "celesta.gates" not in imports


def test_gates_consumes_scoring_result_types() -> None:
    imports = _imported_modules(SRC / "gates.py")
    assert {"celesta.rubrics", "celesta.calibration", "celesta.policies"} <= imports


def test_every_adr_is_linked_from_nav_and_index() -> None:
    mkdocs_yml = (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    index = (ROOT / "docs" / "adr" / "index.md").read_text(encoding="utf-8")
    adrs = sorted(p.name for p in (ROOT / "docs" / "adr").glob("[0-9][0-9][0-9][0-9]-*.md"))
    assert adrs, "expected at least one ADR in docs/adr/"
    for name in adrs:
        assert f"adr/{name}" in mkdocs_yml, f"{name} missing from mkdocs nav"
        assert f"({name})" in index, f"{name} missing from docs/adr/index.md"
