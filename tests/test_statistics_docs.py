"""Keep docs/statistics.md honest: its worked examples run, and its formulas render."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs" / "statistics.md"
_PYTHON_BLOCK = re.compile(r"^```python\n(.*?)^```$", re.DOTALL | re.MULTILINE)


def _snippets() -> list[str]:
    return _PYTHON_BLOCK.findall(PAGE.read_text(encoding="utf-8"))


def test_page_covers_each_method() -> None:
    text = PAGE.read_text(encoding="utf-8")
    for heading in ("bootstrap", "sequential probability ratio test", "calibration error"):
        assert re.search(rf"^## \d\. .*{heading}", text, re.IGNORECASE | re.MULTILINE), heading
    assert text.count("### Assumptions and caveats") == 3


def test_page_has_one_worked_example_per_method() -> None:
    assert len(_snippets()) == 3


@pytest.mark.parametrize("index", range(3))
def test_worked_example_runs(index: int) -> None:
    code = _snippets()[index]
    namespace: dict[str, object] = {"__name__": f"docs_statistics_{index}"}
    exec(compile(code, f"{PAGE}:snippet{index}", "exec"), namespace)


def test_page_is_in_nav_and_math_renders() -> None:
    mkdocs_yml = (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    assert "statistics.md" in mkdocs_yml
    assert "javascripts/mathjax.js" in mkdocs_yml
    assert re.search(r"mathjax@\d+\.\d+\.\d+/", mkdocs_yml), "pin an exact MathJax version"
    assert (ROOT / "docs" / "javascripts" / "mathjax.js").is_file()
