"""The Studio guide stays true: its input examples parse and its pictures exist."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from celesta.cli import parse_gate_results
from celesta.studio.labeling import parse_samples
from celesta.studio.traces_view import load_traces

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "docs" / "studio.md"
EXAMPLE = re.compile(r"<!-- studio-example: (\w+) -->\n```json\n(.*?)```", re.DOTALL)


def _examples() -> dict[str, str]:
    return dict(EXAMPLE.findall(GUIDE.read_text(encoding="utf-8")))


def test_every_input_format_has_an_example() -> None:
    assert set(_examples()) == {"traces", "samples", "results"}


def test_trace_example_loads() -> None:
    (graph,) = load_traces(_examples()["traces"].encode(), "celesta")
    assert graph.diagnose().critical_path_span_ids == ["root", "llm"]


def test_samples_example_loads() -> None:
    samples = parse_samples(_examples()["samples"].encode())
    assert [s.judge_score for s in samples] == [0.91, 0.34]
    assert samples[0].slice_name == "account"


def test_results_example_loads() -> None:
    records = parse_gate_results(_examples()["results"], "guide")
    assert [r.segment for r in records] == [None, "billing"]


def test_screenshots_exist_and_are_small() -> None:
    images = re.findall(r"!\[[^\]]*\]\((assets/studio/[\w.-]+)\)", GUIDE.read_text())
    assert len(images) == 4
    for image in images:
        path = ROOT / "docs" / image
        assert path.is_file(), image
        assert path.stat().st_size < 150_000, image


def test_guide_is_in_the_nav_and_linked_from_the_cli_page() -> None:
    nav = yaml.safe_load((ROOT / "mkdocs.yml").read_text().replace("!!python/name:", ""))["nav"]
    assert {"Studio": "studio.md"} in nav
    assert "(studio.md)" in (ROOT / "docs" / "cli.md").read_text()
