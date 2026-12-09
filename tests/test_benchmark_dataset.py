"""Tests for the synthetic noisy judge-vs-human benchmark set in benchmarks/data/."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from celesta.calibration import CalibrationPair, JudgeCalibrator

ROOT = Path(__file__).resolve().parent.parent
DATA_PATH = ROOT / "benchmarks" / "data" / "noisy_judge_v1.jsonl"
SUMMARY_PATH = ROOT / "benchmarks" / "data" / "noisy_judge_v1.summary.json"
DATASHEET_PATH = ROOT / "benchmarks" / "data" / "DATASHEET.md"
GENERATOR_PATH = ROOT / "benchmarks" / "build_noisy_dataset.py"
SLICES = {"retrieval_qa", "tool_use", "summarization", "refusal"}


def _load_generator() -> ModuleType:
    spec = importlib.util.spec_from_file_location("build_noisy_dataset", GENERATOR_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def rows() -> list[dict[str, Any]]:
    with DATA_PATH.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh]


def test_committed_file_matches_generator(tmp_path: Path) -> None:
    gen = _load_generator()
    out = tmp_path / "regenerated.jsonl"
    gen.write_jsonl(gen.build_rows(), out)
    assert out.read_bytes() == DATA_PATH.read_bytes()


def test_schema_and_slices(rows: list[dict[str, Any]]) -> None:
    assert len(rows) == 240
    assert len({r["sample_id"] for r in rows}) == len(rows)
    assert {r["slice_name"] for r in rows} == SLICES
    for slice_name in SLICES:
        assert sum(r["slice_name"] == slice_name for r in rows) == 60
    for r in rows:
        assert set(r) == {
            "sample_id",
            "slice_name",
            "task",
            "annotator_labels",
            "human_score",
            "judge_score",
            "judge_confidence",
        }
        assert r["task"]
        assert set(r["annotator_labels"]) == {"a", "b", "c"}
        assert set(r["annotator_labels"].values()) <= {0, 1}


def test_human_score_is_annotator_majority(rows: list[dict[str, Any]]) -> None:
    for r in rows:
        votes = sum(r["annotator_labels"].values())
        assert r["human_score"] == (1.0 if votes >= 2 else 0.0)


def test_rows_load_as_calibration_pairs(rows: list[dict[str, Any]]) -> None:
    pairs = [
        CalibrationPair(
            sample_id=r["sample_id"],
            human_score=r["human_score"],
            judge_score=r["judge_score"],
            judge_confidence=r["judge_confidence"],
            slice_name=r["slice_name"],
        )
        for r in rows
    ]
    report = JudgeCalibrator(pass_threshold=0.5).evaluate(pairs)
    assert report.sample_count == 240
    assert len(report.slices) == 4


def test_data_is_genuinely_noisy(rows: list[dict[str, Any]]) -> None:
    disagreements = sum(len(set(r["annotator_labels"].values())) > 1 for r in rows)
    assert 0.10 * len(rows) < disagreements < 0.50 * len(rows)

    pairs = [
        CalibrationPair(
            sample_id=r["sample_id"],
            human_score=r["human_score"],
            judge_score=r["judge_score"],
            judge_confidence=r["judge_confidence"],
            slice_name=r["slice_name"],
        )
        for r in rows
    ]
    report = JudgeCalibrator(pass_threshold=0.5).evaluate(pairs)
    # The judge is useful but imperfect: neither random nor in perfect agreement.
    assert 0.3 < report.cohens_kappa < 0.9
    assert report.ece > 0.02
    tool_use = next(s for s in report.slices if s.slice_name == "tool_use")
    assert tool_use.false_pass_rate > report.false_pass_rate - 1e-9


def test_generator_is_seed_dependent() -> None:
    gen = _load_generator()
    assert gen.build_rows(seed=1, per_slice=5) == gen.build_rows(seed=1, per_slice=5)
    assert gen.build_rows(seed=1, per_slice=5) != gen.build_rows(seed=2, per_slice=5)


def test_summary_and_checksum_match_data() -> None:
    gen = _load_generator()
    rows = gen.build_rows()
    assert SUMMARY_PATH.read_text(encoding="utf-8") == gen.render_summary(rows)

    summary = json.loads(SUMMARY_PATH.read_text(encoding="utf-8"))
    digest = hashlib.sha256(DATA_PATH.read_bytes()).hexdigest()
    assert summary["sha256"] == digest
    assert digest in DATASHEET_PATH.read_text(encoding="utf-8")


def _pct(rate: float) -> str:
    return f"{rate * 100:.1f}%"


def test_datasheet_table_matches_summary() -> None:
    summary = json.loads(SUMMARY_PATH.read_text(encoding="utf-8"))
    datasheet = DATASHEET_PATH.read_text(encoding="utf-8")
    groups = {f"`{name}`": stats for name, stats in summary["slices"].items()}
    groups["**All**"] = summary["overall"]
    for label, stats in groups.items():
        row = (
            f"| {label} | {stats['rows']} | {_pct(stats['human_pass_rate'])} | "
            f"{_pct(stats['judge_pass_rate'])} | {_pct(stats['annotators_unanimous_rate'])} |"
        )
        assert row in datasheet, f"Datasheet row out of date: {row}"


def test_check_mode(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    gen = _load_generator()
    assert gen.main(["--check"]) == 0
    assert "up to date" in capsys.readouterr().out

    rows = gen.build_rows()
    rows[0] = rows[0] | {"judge_score": 0.0}
    monkeypatch.setattr(gen, "build_rows", lambda: rows)
    assert gen.main(["--check"]) == 1
    assert "noisy_judge_v1.jsonl" in capsys.readouterr().out
