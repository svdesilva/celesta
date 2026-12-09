"""Tests for celesta.calibration and celesta.gates statistical primitives."""

from __future__ import annotations

import pytest

from celesta.calibration import CalibrationPair, JudgeCalibrator
from celesta.gates import (
    GateThresholds,
    ModelCandidate,
    PromotionGate,
    SPRTTest,
    bootstrap_compare,
    pareto_frontier,
)
from celesta.rubrics import CriterionResult, EvalResult


def _make_eval_results(
    scores: list[float], veto_indices: set[int] | None = None
) -> list[EvalResult]:
    vetos = veto_indices or set()
    out: list[EvalResult] = []
    for idx, sc in enumerate(scores):
        vetoed = idx in vetos
        out.append(
            EvalResult(
                sample_id=f"s{idx}",
                rubric_name="test",
                rubric_version="1.0.0",
                overall_score=sc,
                passed=(sc >= 0.75 and not vetoed),
                veto_triggered=vetoed,
                confidence=0.9,
                criteria=[
                    CriterionResult(
                        name="quality",
                        weight=1.0,
                        score=sc,
                        passed=(sc >= 0.75 and not vetoed),
                        veto_triggered=vetoed,
                        rationale="ok",
                    )
                ],
            )
        )
    return out


def test_judge_calibrator_detects_miscalibrated_slice() -> None:
    pairs = (
        [
            CalibrationPair(
                sample_id=f"e{i}",
                human_score=0.9,
                judge_score=0.88,
                judge_confidence=0.9,
                slice_name="easy",
            )
            for i in range(10)
        ]
        + [
            CalibrationPair(
                sample_id=f"n{i}",
                human_score=0.3,
                judge_score=0.25,
                judge_confidence=0.25,
                slice_name="easy",
            )
            for i in range(6)
        ]
        + [
            # Adversarial slice: judge rubber-stamps failures!
            CalibrationPair(
                sample_id=f"a{i}",
                human_score=0.2,
                judge_score=0.85,
                judge_confidence=0.9,
                slice_name="adversarial",
            )
            for i in range(6)
        ]
    )

    report = JudgeCalibrator(pass_threshold=0.75).evaluate(pairs)
    assert report.is_trustworthy is False
    assert any("adversarial" in w for w in report.warnings)
    assert report.false_pass_rate > 0.15


def test_bootstrap_and_sprt_and_pareto() -> None:
    base = [0.72, 0.75, 0.70, 0.74, 0.71, 0.73, 0.76, 0.72]
    cand = [0.85, 0.88, 0.84, 0.89, 0.86, 0.87, 0.90, 0.85]
    boot = bootstrap_compare(base, cand, seed=7)
    assert boot.mean_delta > 0.10
    assert boot.ci_low > 0.0

    sprt = SPRTTest(p0=0.70, p1=0.90, alpha=0.05, beta=0.10)
    promote_res = sprt.evaluate([True] * 25)
    assert promote_res.status == "promote"

    reject_res = sprt.evaluate([False] * 10)
    assert reject_res.status == "reject"

    front = pareto_frontier(
        [
            ModelCandidate(
                name="small-fast", quality_score=0.82, p95_latency_ms=420, cost_per_task_usd=0.002
            ),
            ModelCandidate(
                name="large-best", quality_score=0.92, p95_latency_ms=1400, cost_per_task_usd=0.015
            ),
            ModelCandidate(
                name="bloated-dominated",
                quality_score=0.80,
                p95_latency_ms=1600,
                cost_per_task_usd=0.020,
            ),
        ]
    )
    by_name = {p.candidate.name: p for p in front}
    assert by_name["small-fast"].is_pareto_optimal is True
    assert by_name["large-best"].is_pareto_optimal is True
    assert by_name["bloated-dominated"].is_pareto_optimal is False
    assert "large-best" in by_name["bloated-dominated"].dominated_by


def test_promotion_gate_ship_and_rollback_memos() -> None:
    gate = PromotionGate(
        GateThresholds(min_pass_rate=0.80, max_veto_rate=0.0, max_p95_latency_ms=1500)
    )

    base = _make_eval_results([0.76, 0.78, 0.74, 0.80, 0.75, 0.77])
    better = _make_eval_results([0.88, 0.90, 0.86, 0.91, 0.87, 0.89])
    ship = gate.evaluate(
        "support-agent-v2",
        base,
        better,
        candidate_latencies_ms=[600, 750, 820, 910, 1020, 1100],
        candidate_costs_usd=[0.008] * 6,
    )
    assert ship.verdict == "SHIP"
    memo = ship.to_markdown()
    assert "Launch Gate Decision Memo" in memo
    assert "`SHIP`" in memo

    worse = _make_eval_results([0.55, 0.60, 0.50, 0.58, 0.62, 0.54], veto_indices={2})
    rollback = gate.evaluate("support-agent-bad", base, worse)
    assert rollback.verdict == "ROLLBACK"
    assert rollback.candidate_veto_rate == pytest.approx(1 / 6, abs=1e-5)
