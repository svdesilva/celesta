"""Run the usage snippets in docs/api so the API reference cannot drift from the code."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

API_DOCS = Path(__file__).resolve().parents[1] / "docs" / "api"
SRC = Path(__file__).resolve().parents[1] / "src" / "celesta"
# Modules whose page carries a runnable "## Usage" snippet. The importers (otel, langfuse)
# read files from disk, so their pages show usage without running it here.
MODULES = [
    "adapters",
    "calibration",
    "gates",
    "github_comment",
    "policies",
    "pytest_plugin",
    "rubrics",
    "traces",
]
IMPORTERS = ["langfuse", "otel"]
_PYTHON_BLOCK = re.compile(r"^```python\n(.*?)^```$", re.DOTALL | re.MULTILINE)


def _snippets(page: Path) -> list[str]:
    return _PYTHON_BLOCK.findall(page.read_text(encoding="utf-8"))


def test_every_module_has_an_api_page() -> None:
    public = sorted(p.stem for p in SRC.glob("*.py") if p.stem not in {"__init__", "cli"})
    assert sorted(p.stem for p in API_DOCS.glob("*.md")) == public == sorted(MODULES + IMPORTERS)


@pytest.mark.parametrize("module", IMPORTERS)
def test_importer_page_has_reference(module: str) -> None:
    text = (API_DOCS / f"{module}.md").read_text(encoding="utf-8")
    assert f"::: celesta.{module}" in text
    assert _snippets(API_DOCS / f"{module}.md"), f"{module}.md has no python example"


@pytest.mark.parametrize("module", MODULES)
def test_api_page_has_reference_and_usage(module: str) -> None:
    text = (API_DOCS / f"{module}.md").read_text(encoding="utf-8")
    assert f"::: celesta.{module}" in text
    assert "## Usage" in text
    assert _snippets(API_DOCS / f"{module}.md"), f"{module}.md has no python snippet"


@pytest.mark.parametrize("module", MODULES)
def test_api_page_snippets_run(module: str) -> None:
    page = API_DOCS / f"{module}.md"
    for index, code in enumerate(_snippets(page)):
        namespace: dict[str, object] = {"__name__": f"docs_api_{module}_{index}"}
        exec(compile(code, f"{page}:snippet{index}", "exec"), namespace)
