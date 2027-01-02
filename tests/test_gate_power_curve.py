"""PromotionGate.power_curve: detectable margin and achieved power by sample size."""

from __future__ import annotations

from statistics import NormalDist

import numpy as np
import pytest

from celesta import EvalResult, GateThresholds, PowerCurve, PromotionGate, bootstrap_compare


def _results(prefix: str, scores: np.ndarray) -> list[EvalResult]:
    return [
        EvalResult(
            sample_id=f"{prefix}{i}",
            rubric_name="r",
            rubric_version="1",
            overall_score=float(s),
            passed=True,
            veto_triggered=False,
            confidence=1.0,
            criteria=[],
        )
        for i, s in enumerate(scores)
    ]


def test_curve_matches_the_closed_forms() -> None:
    curve = PromotionGate.power_curve(0.1, 0.02, sample_sizes=[60, 197, 400])
    normal = NormalDist()
    z_alpha = normal.inv_cdf(0.975)
    z_total = z_alpha + normal.inv_cdf(0.8)
    assert curve.required_sample_size == 197
    assert [p.sample_size for p in curve.points] == [60, 197, 400]
    for point in curve.points:
        n = point.sample_size
        assert point.detectable_margin == pytest.approx(z_total * 0.1 / n**0.5, abs=1e-6)
        assert point.power == pytest.approx(normal.cdf(0.02 * n**0.5 / 0.1 - z_alpha), abs=1e-6)
    # At the required size the detectable margin is the margin and the power is the target.
    at_required = next(p for p in curve.points if p.required)
    assert at_required.detectable_margin == pytest.approx(0.02, abs=5e-4)
    assert at_required.power == pytest.approx(0.8, abs=5e-3)


def test_curve_is_monotone_in_sample_size() -> None:
    curve = PromotionGate.power_curve(0.12, 0.03)
    sizes = [p.sample_size for p in curve.points]
    assert sizes == sorted(sizes) and len(sizes) == len(set(sizes))
    margins = [p.detectable_margin for p in curve.points]
    powers = [p.power for p in curve.points]
    assert margins == sorted(margins, reverse=True)
    assert powers == sorted(powers)
    assert 0.0 < powers[0] < 1.0


def test_default_ladder_includes_required_and_current_sizes() -> None:
    curve = PromotionGate.power_curve(0.1, 0.02, current_sample_size=60)
    sizes = [p.sample_size for p in curve.points]
    assert {25, 50, 100, 200, 400, 800, 1600, 3200, 197, 60} <= set(sizes)
    assert [p.sample_size for p in curve.points if p.current] == [60]
    assert [p.sample_size for p in curve.points if p.required] == [197]


def test_current_size_equal_to_a_ladder_size_is_not_duplicated() -> None:
    curve = PromotionGate.power_curve(0.1, 0.02, current_sample_size=100)
    sizes = [p.sample_size for p in curve.points]
    assert sizes.count(100) == 1
    assert next(p for p in curve.points if p.sample_size == 100).current


def test_zero_delta_sd_means_full_power_everywhere() -> None:
    curve = PromotionGate.power_curve(0.0, 0.02, sample_sizes=[2, 10])
    assert curve.required_sample_size == 2
    assert all(p.power == 1.0 and p.detectable_margin == 0.0 for p in curve.points)


def test_rejects_bad_inputs() -> None:
    with pytest.raises(ValueError, match="margin"):
        PromotionGate.power_curve(0.1, 0.0)
    with pytest.raises(ValueError, match=">= 2"):
        PromotionGate.power_curve(0.1, 0.02, sample_sizes=[1, 10])
    with pytest.raises(ValueError):
        PromotionGate.power_curve(0.1, 0.02, power=1.0)


def test_achieved_power_matches_a_bootstrap_simulation() -> None:
    """At n=60 with sd 0.1 and a 0.02 margin the check should pass about a third of the time."""
    sd, margin, n = 0.1, 0.02, 60
    predicted = next(
        p.power for p in PromotionGate.power_curve(sd, margin, sample_sizes=[n]).points
    )
    assert 0.3 < predicted < 0.4
    rng = np.random.default_rng(3)
    passes = 0
    trials = 300
    for trial in range(trials):
        diffs = rng.normal(0.0, sd, n)
        boot = bootstrap_compare(np.zeros(n).tolist(), diffs.tolist(), n_resamples=800, seed=trial)
        passes += boot.ci_low >= -margin
    assert abs(passes / trials - predicted) < 0.08


def test_markdown_marks_the_current_and_required_rows() -> None:
    curve = PromotionGate.power_curve(0.1, 0.02, sample_sizes=[60], current_sample_size=60)
    text = curve.to_markdown()
    assert "| 60 (this run) |" in text
    assert "| 197 (needed) |" in text
    assert "Power vs `0.020`" in text
    assert PowerCurve.model_validate_json(curve.model_dump_json()) == curve


def test_gate_decision_carries_the_curve_and_the_memo_shows_it() -> None:
    rng = np.random.default_rng(0)
    base = rng.uniform(0.6, 0.9, 40)
    cand = base + rng.normal(0.0, 0.1, 40)
    decision = PromotionGate().evaluate("r", _results("b", base), _results("c", cand))
    curve = decision.power_curve
    assert curve is not None
    assert curve.required_sample_size == decision.required_sample_size
    assert curve.margin == 0.02 and curve.target_power == 0.8 and curve.alpha == 0.05
    here = next(p for p in curve.points if p.current)
    assert here.sample_size == decision.sample_count == 40
    check = next(c for c in decision.checks if c.name == "sample_size")
    assert f"Power at this size: {here.power:.0%}" in check.detail
    memo = decision.to_markdown()
    assert "## Power Curve" in memo and "| 40 (this run) |" in memo
    assert memo.index("## Power Curve") < memo.index("## Rollback Posture")


def test_curve_follows_the_configured_margin_and_power() -> None:
    rng = np.random.default_rng(1)
    base = rng.uniform(0.6, 0.9, 50)
    cand = base + rng.normal(0.0, 0.1, 50)
    thresholds = GateThresholds(max_regression=0.05, min_power=0.9)
    decision = PromotionGate(thresholds).evaluate("r", _results("b", base), _results("c", cand))
    assert decision.power_curve is not None
    assert decision.power_curve.margin == 0.05
    assert decision.power_curve.target_power == 0.9


@pytest.mark.parametrize(
    "thresholds", [GateThresholds(min_power=None), GateThresholds(max_regression=0)]
)
def test_no_curve_when_the_sample_size_check_is_off(thresholds: GateThresholds) -> None:
    rng = np.random.default_rng(2)
    base = rng.uniform(0.6, 0.9, 40)
    decision = PromotionGate(thresholds).evaluate("r", _results("b", base), _results("c", base))
    assert decision.power_curve is None
    assert "## Power Curve" not in decision.to_markdown()
