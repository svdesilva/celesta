"""The segment_non_regression gate check, its memo table and the CLI `segment` column."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from celesta import EvalResult, GateThresholds, PromotionGate, SegmentResult
from celesta.cli import main


def _result(sample_id: str, score: float) -> EvalResult:
    return EvalResult(
        sample_id=sample_id,
        rubric_name="r",
        rubric_version="1",
        overall_score=score,
        passed=True,
        veto_triggered=False,
        confidence=1.0,
        criteria=[],
    )


def _scenario(
    sizes_and_deltas: dict[str, tuple[int, float]], seed: int = 0
) -> tuple[list[EvalResult], list[EvalResult], dict[str, str]]:
    rng = np.random.default_rng(seed)
    base: list[EvalResult] = []
    cand: list[EvalResult] = []
    segments: dict[str, str] = {}
    for name, (n, delta) in sizes_and_deltas.items():
        b = rng.uniform(0.7, 0.9, n)
        c = np.clip(b + delta + rng.normal(0.0, 0.03, n), 0, 1)
        for i in range(n):
            sid = f"{name}-{i:04d}"
            base.append(_result(sid, float(b[i])))
            cand.append(_result(sid, float(c[i])))
            segments[sid] = name
    return base, cand, segments


# English improves, Spanish drops 10 points, French is too small to judge. Overall: +0.013.
MIXED = {"en": (400, 0.03), "es": (60, -0.10), "fr": (8, -0.2)}


def test_overall_pass_hides_a_regressed_segment_without_segments() -> None:
    base, cand, _ = _scenario(MIXED)
    decision = PromotionGate().evaluate("r", base, cand)
    assert decision.verdict == "SHIP"
    assert decision.segments == []
    assert all(c.name != "segment_non_regression" for c in decision.checks)


def test_regressed_segment_holds_the_release() -> None:
    base, cand, segments = _scenario(MIXED)
    decision = PromotionGate().evaluate("r", base, cand, segments=segments)
    by_name = {s.segment: s for s in decision.segments}
    assert set(by_name) == {"en", "es", "fr"}
    assert by_name["es"].judged and by_name["es"].regressed
    assert by_name["en"].judged and not by_name["en"].regressed
    assert not by_name["fr"].judged and by_name["fr"].sample_count == 8
    # Bonferroni across the two judged segments.
    assert by_name["es"].alpha == pytest.approx(0.025)

    check = next(c for c in decision.checks if c.name == "segment_non_regression")
    assert not check.passed
    assert check.severity == "blocker"
    assert "Regressed: es" in check.detail
    assert "1 too small" in check.detail
    assert decision.verdict == "HOLD"

    memo = decision.to_markdown()
    assert "## Segments" in memo
    assert "| `es` | 60 |" in memo and "REGRESSED" in memo
    assert "| `fr` | 8 | | | too small |" in memo
    assert "97.5%" in memo


def test_small_drop_within_margin_is_not_a_regression() -> None:
    base, cand, segments = _scenario({"en": (300, 0.0), "es": (300, -0.03)})
    decision = PromotionGate(GateThresholds(max_regression=0.05)).evaluate(
        "r", base, cand, segments=segments
    )
    es = next(s for s in decision.segments if s.segment == "es")
    assert es.ci_high is not None and es.ci_high < 0, "the drop is real..."
    assert not es.regressed, "...but smaller than max_segment_regression (0.05)"
    check = next(c for c in decision.checks if c.name == "segment_non_regression")
    assert check.passed


def test_noisy_drop_in_a_small_segment_is_not_flagged() -> None:
    # Mean drop 0.06 (past the 0.05 margin) but deltas of +/-0.3: the CI straddles zero.
    base, cand, segments = [], [], {}
    for i in range(24):
        sid = f"s{i}"
        base.append(_result(sid, 0.5))
        cand.append(_result(sid, 0.5 - 0.06 + (0.3 if i % 2 else -0.3)))
        segments[sid] = "tiny"
    decision = PromotionGate().evaluate("r", base, cand, segments=segments)
    seg = decision.segments[0]
    assert seg.mean_delta == pytest.approx(-0.06)
    assert seg.judged and seg.ci_high is not None and seg.ci_high > 0
    assert not seg.regressed


def test_samples_missing_from_one_run_are_ignored() -> None:
    base, cand, segments = _scenario({"en": (40, 0.0)})
    decision = PromotionGate().evaluate("r", base, cand[:30], segments=segments)
    assert decision.segments == [
        SegmentResult(
            segment="en",
            sample_count=30,
            baseline_mean=decision.segments[0].baseline_mean,
            candidate_mean=decision.segments[0].candidate_mean,
            mean_delta=decision.segments[0].mean_delta,
            ci_low=decision.segments[0].ci_low,
            ci_high=decision.segments[0].ci_high,
            alpha=0.05,
            judged=True,
            regressed=False,
        )
    ]


def test_no_judged_segments_passes_with_a_note() -> None:
    base, cand, segments = _scenario({"a": (5, -0.3), "b": (5, -0.3)})
    thresholds = GateThresholds(max_regression=1.0, min_lift=-1.0)
    decision = PromotionGate(thresholds).evaluate("r", base, cand, segments=segments)
    check = next(c for c in decision.checks if c.name == "segment_non_regression")
    assert check.passed
    assert "0 segment(s) judged" in check.detail
    assert "2 too small" in check.detail


def test_cli_reads_the_segment_column(tmp_path: Path) -> None:
    base, cand, segments = _scenario(MIXED)

    def write(path: Path, rows: list[EvalResult], with_segment: bool) -> Path:
        lines = []
        for r in rows:
            row: dict[str, object] = {"sample_id": r.sample_id, "score": r.overall_score}
            if with_segment:
                row["segment"] = segments[r.sample_id]
            lines.append(json.dumps(row))
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    config = tmp_path / "celesta.yml"
    config.write_text("release: seg\nthresholds:\n  min_pass_rate: 0.0\n", encoding="utf-8")
    out = tmp_path / "decision.json"
    plain = [
        "gate",
        str(config),
        str(write(tmp_path / "b.jsonl", base, False)),
        str(write(tmp_path / "c.jsonl", cand, False)),
        "--json",
        str(out),
    ]
    main(plain)
    assert json.loads(out.read_text())["segments"] == []

    segmented = [
        "gate",
        str(config),
        str(write(tmp_path / "b.jsonl", base, True)),
        str(write(tmp_path / "c.jsonl", cand, False)),
        "--json",
        str(out),
    ]
    main(segmented)
    decision = json.loads(out.read_text())
    assert decision["verdict"] == "HOLD"
    assert {s["segment"] for s in decision["segments"] if s["regressed"]} == {"es"}
