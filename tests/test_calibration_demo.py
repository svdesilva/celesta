"""The calibration demo on the noisy benchmark set reports imperfect, honest numbers."""

from __future__ import annotations

import importlib.util
import re
import sys
from functools import cache
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_PATH = ROOT / "examples" / "calibration_noisy_judge.py"
DOCS_PATH = ROOT / "docs" / "examples.md"


@cache
def _example() -> ModuleType:
    spec = importlib.util.spec_from_file_location("calibration_noisy_judge", EXAMPLE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # Register before exec so the example's dataclasses can resolve their module.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@cache
def _result() -> object:
    return _example().run(n_boot=100)


def test_demo_metrics_are_imperfect_and_bounded() -> None:
    result = _result()
    report = result.report  # type: ignore[attr-defined]

    assert report.sample_count == 240
    assert 0.0 < report.cohens_kappa < 1.0
    assert report.ece > 0.0
    assert report.false_pass_rate > 0.0 and report.false_fail_rate > 0.0
    for name, interval in result.intervals.items():  # type: ignore[attr-defined]
        assert interval.low < interval.high, name
        assert interval.low <= interval.estimate <= interval.high, name


def test_demo_does_not_call_the_judge_trustworthy() -> None:
    report = _result().report  # type: ignore[attr-defined]

    assert not report.is_trustworthy
    assert any("false-pass rate" in w for w in report.warnings)


def test_demo_surfaces_the_slice_biases_built_into_the_dataset() -> None:
    # The datasheet documents a lenient judge on tool_use and a harsh one on summarization.
    slices = {s.slice_name: s for s in _result().report.slices}  # type: ignore[attr-defined]

    assert set(slices) == {"refusal", "retrieval_qa", "summarization", "tool_use"}
    assert max(slices.values(), key=lambda s: s.mean_bias).slice_name == "tool_use"
    assert min(slices.values(), key=lambda s: s.mean_bias).slice_name == "summarization"
    assert slices["summarization"].false_pass_rate < slices["tool_use"].false_pass_rate


def test_annotator_agreement_is_reported_for_every_pair() -> None:
    kappas = _result().annotator_kappa  # type: ignore[attr-defined]

    assert set(kappas) == {"a-b", "a-c", "b-c"}
    assert all(0.0 < k < 1.0 for k in kappas.values())


def test_markdown_report_and_cli(capsys: pytest.CaptureFixture[str]) -> None:
    assert _example().main(["--n-boot", "20"]) == 0
    out = capsys.readouterr().out

    for heading in ("# Judge calibration", "## Slices", "## Reliability diagram", "## Warnings"):
        assert heading in out
    assert "NOT trustworthy" in out
    assert "| [0.9, 1.0] |" in out  # the last ECE bin is closed on the right


def test_plot_writes_png(tmp_path: Path) -> None:
    pytest.importorskip("matplotlib")
    out = tmp_path / "reliability.png"

    _example().plot_reliability(_result().report, out)  # type: ignore[attr-defined]

    assert out.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_docs_quote_the_numbers_the_demo_produces() -> None:
    # Point estimates do not depend on the bootstrap, so the docs table must match exactly.
    text = DOCS_PATH.read_text(encoding="utf-8")
    report = _result().report  # type: ignore[attr-defined]
    for label, value in (
        ("Cohen's kappa", report.cohens_kappa),
        ("ECE (10 bins)", report.ece),
        ("False-pass rate", report.false_pass_rate),
    ):
        match = re.search(rf"\| {re.escape(label)} \| ([0-9.]+) \|", text)
        assert match is not None, f"{label!r} row missing from docs/examples.md"
        assert match.group(1) == f"{value:.3f}", label
