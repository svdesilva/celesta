"""Keep the launch post honest: its code blocks run, so its numbers match the package."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BLOG = ROOT / "docs" / "blog"
POST = BLOG / "why-ship-gates-need-statistics.md"
_PYTHON_BLOCK = re.compile(r"^```python\n(.*?)^```$", re.DOTALL | re.MULTILINE)
_LOCAL_LINK = re.compile(r"\]\((?!https?://)([^)#]+)(?:#[^)]*)?\)")


def _snippets() -> list[str]:
    return _PYTHON_BLOCK.findall(POST.read_text(encoding="utf-8"))


def test_post_has_one_example_per_argument() -> None:
    text = POST.read_text(encoding="utf-8")
    assert len(re.findall(r"^## \d\. ", text, re.MULTILINE)) == 3
    assert len(_snippets()) == 3


@pytest.mark.parametrize("index", range(3))
def test_post_example_runs(index: int, monkeypatch: pytest.MonkeyPatch) -> None:
    # The judge example reads the benchmark set relative to a repository checkout.
    monkeypatch.chdir(ROOT)
    namespace: dict[str, object] = {"__name__": f"docs_blog_{index}"}
    exec(compile(_snippets()[index], f"{POST}:snippet{index}", "exec"), namespace)


def test_prose_table_matches_asserted_numbers() -> None:
    text = POST.read_text(encoding="utf-8")
    for row in (
        "| 4-point regression | 25 | 20.5% | 1.0% |",
        "| no change | 25 | 53.0% | 12.0% |",
        "| 3-point improvement | 400 | 99.5% | 99.5% |",
    ):
        assert row in text, row


def test_relative_links_resolve() -> None:
    for page in (POST, BLOG / "index.md"):
        for target in _LOCAL_LINK.findall(page.read_text(encoding="utf-8")):
            assert (page.parent / target).resolve().is_file(), f"{page.name}: {target}"


def test_blog_is_in_nav() -> None:
    mkdocs_yml = (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    assert "blog/index.md" in mkdocs_yml
    assert "blog/why-ship-gates-need-statistics.md" in mkdocs_yml
