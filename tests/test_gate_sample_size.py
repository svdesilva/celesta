"""The sample_size gate check and PromotionGate.required_sample_size."""

from __future__ import annotations

import numpy as np
import pytest

from celesta import EvalResult, GateThresholds, PromotionGate, bootstrap_compare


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


def _paired(n: int, delta_sd: float, seed: int = 0) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    base = rng.uniform(0.6, 0.9, n)
    return base, base + rng.normal(0.0, delta_sd, n)


def test_required_sample_size_matches_closed_form() -> None:
    # ((1.95996 + 0.84162) * 0.1 / 0.02) ** 2 = 196.2 -> 197
    assert PromotionGate.required_sample_size(0.1, 0.02) == 197
    assert PromotionGate.required_sample_size(0.1, 0.04) == 50
    assert PromotionGate.required_sample_size(0.0, 0.02) == 2


def test_required_sample_size_grows_with_power_and_shrinks_with_margin() -> None:
    n80 = PromotionGate.required_sample_size(0.1, 0.02, power=0.8)
    n90 = PromotionGate.required_sample_size(0.1, 0.02, power=0.9)
    assert n90 > n80 > PromotionGate.required_sample_size(0.1, 0.03)


@pytest.mark.parametrize(
    ("std", "margin", "alpha", "power"),
    [(0.1, 0.0, 0.05, 0.8), (-0.1, 0.02, 0.05, 0.8), (0.1, 0.02, 0.0, 0.8), (0.1, 0.02, 0.05, 1)],
)
def test_required_sample_size_rejects_bad_inputs(
    std: float, margin: float, alpha: float, power: float
) -> None:
    with pytest.raises(ValueError):
        PromotionGate.required_sample_size(std, margin, alpha=alpha, power=power)


def test_required_sample_size_gives_the_promised_power() -> None:
    """At the computed n, an equally good candidate passes the CI check ~80% of the time."""
    sd, margin = 0.1, 0.02
    n = PromotionGate.required_sample_size(sd, margin)
    rng = np.random.default_rng(7)
    passes = 0
    trials = 300
    for trial in range(trials):
        diffs = rng.normal(0.0, sd, n)
        boot = bootstrap_compare(np.zeros(n).tolist(), diffs.tolist(), n_resamples=800, seed=trial)
        passes += boot.ci_low >= -margin
    assert 0.72 <= passes / trials <= 0.88


def test_small_eval_set_warns_but_does_not_block_by_default() -> None:
    base, cand = _paired(40, 0.1)
    decision = PromotionGate().evaluate("r", _results("b", base), _results("c", cand))
    check = next(c for c in decision.checks if c.name == "sample_size")
    assert not check.passed
    assert check.severity == "warning"
    assert decision.sample_count == 40
    expected = PromotionGate.required_sample_size(float(np.std(cand - base, ddof=1)), 0.02)
    assert decision.required_sample_size == expected
    assert f"{expected} needed" in check.detail
    assert "Samples (needed for the power target)" in decision.to_markdown()


def test_large_enough_eval_set_passes() -> None:
    base, cand = _paired(300, 0.1)
    decision = PromotionGate().evaluate("r", _results("b", base), _results("c", cand))
    check = next(c for c in decision.checks if c.name == "sample_size")
    assert check.passed
    assert decision.required_sample_size is not None
    assert decision.required_sample_size <= 300


def test_require_adequate_sample_turns_it_into_a_blocker() -> None:
    base, cand = _paired(40, 0.1)
    thresholds = GateThresholds(require_adequate_sample=True, max_regression=0.5)
    decision = PromotionGate(thresholds).evaluate("r", _results("b", base), _results("c", cand))
    check = next(c for c in decision.checks if c.name == "sample_size")
    assert check.passed, "a 0.5 margin is easy to detect with 40 samples"

    strict = GateThresholds(require_adequate_sample=True)
    decision = PromotionGate(strict).evaluate("r", _results("b", base), _results("c", cand))
    check = next(c for c in decision.checks if c.name == "sample_size")
    assert check.severity == "blocker"
    assert not check.passed
    assert decision.verdict == "HOLD"


def test_unpaired_inputs_use_the_smaller_arm() -> None:
    rng = np.random.default_rng(1)
    base = rng.uniform(0.6, 0.9, 120)
    cand = rng.uniform(0.6, 0.9, 80)
    decision = PromotionGate().evaluate("r", _results("b", base), _results("c", cand))
    check = next(c for c in decision.checks if c.name == "sample_size")
    assert decision.sample_count == 80
    assert "paired" not in check.detail


@pytest.mark.parametrize(
    "thresholds", [GateThresholds(min_power=None), GateThresholds(max_regression=0)]
)
def test_check_is_skipped_when_disabled_or_margin_is_zero(thresholds: GateThresholds) -> None:
    base, cand = _paired(40, 0.1)
    decision = PromotionGate(thresholds).evaluate("r", _results("b", base), _results("c", cand))
    assert all(c.name != "sample_size" for c in decision.checks)
    assert decision.required_sample_size is None
