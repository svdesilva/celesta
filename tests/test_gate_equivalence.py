"""The TOST equivalence test, the `equivalence` gate check and its memo row."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from celesta import (
    EquivalenceResult,
    EvalResult,
    GateConfig,
    GateThresholds,
    PromotionGate,
    bootstrap_compare,
    equivalence_test,
)
from celesta.cli import main


def _scores(
    n: int, shift: float, noise: float = 0.05, seed: int = 0
) -> tuple[list[float], list[float]]:
    rng = np.random.default_rng(seed)
    base = rng.uniform(0.6, 0.9, n)
    cand = np.clip(base + shift + rng.normal(0.0, noise, n), 0.0, 1.0)
    return base.tolist(), cand.tolist()


def _results(scores: list[float]) -> list[EvalResult]:
    return [
        EvalResult(
            sample_id=f"s{i}",
            rubric_name="r",
            rubric_version="1",
            overall_score=s,
            passed=s >= 0.6,
            veto_triggered=False,
            confidence=1.0,
            criteria=[],
        )
        for i, s in enumerate(scores)
    ]


def test_neutral_change_is_equivalent_within_margin() -> None:
    base, cand = _scores(300, shift=0.0)
    result = equivalence_test(base, cand, margin=0.02)
    assert isinstance(result, EquivalenceResult)
    assert result.paired
    assert result.equivalent
    assert -0.02 < result.ci_low < result.mean_delta < result.ci_high < 0.02
    assert result.p_value == max(result.p_value_lower, result.p_value_upper) <= 0.05


def test_tost_interval_is_the_90_percent_interval_of_the_same_resamples() -> None:
    base, cand = _scores(200, shift=0.0)
    boot95 = bootstrap_compare(base, cand)
    boot90 = bootstrap_compare(base, cand, alpha=0.10)
    tost = equivalence_test(base, cand, margin=0.02)
    assert tost.alpha == 0.05
    assert (tost.ci_low, tost.ci_high) == (boot90.ci_low, boot90.ci_high)
    assert tost.mean_delta == boot95.mean_delta
    # The TOST interval is narrower than the two-sided 95% interval from the same draws.
    assert boot95.ci_low < tost.ci_low and tost.ci_high < boot95.ci_high


@pytest.mark.parametrize("shift", [-0.05, 0.05])
def test_a_real_shift_in_either_direction_is_not_equivalent(shift: float) -> None:
    base, cand = _scores(300, shift=shift)
    result = equivalence_test(base, cand, margin=0.02)
    assert not result.equivalent
    assert result.p_value > 0.05
    if shift < 0:
        assert result.p_value_lower > 0.05 and result.p_value_upper == 0.0
    else:
        assert result.p_value_upper > 0.05 and result.p_value_lower == 0.0


def test_too_few_samples_cannot_show_equivalence() -> None:
    base, cand = _scores(12, shift=0.0, noise=0.15)
    result = equivalence_test(base, cand, margin=0.02)
    assert not result.equivalent, "a wide interval must not pass as equivalent"


def test_unpaired_runs_are_supported() -> None:
    base, cand = _scores(300, shift=0.0)
    result = equivalence_test(base, cand[:-1], margin=0.05)
    assert not result.paired
    assert result.equivalent


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"margin": 0.0}, "margin"),
        ({"margin": -0.01}, "margin"),
        ({"margin": 0.02, "alpha": 0.5}, "alpha"),
        ({"margin": 0.02, "alpha": 0.0}, "alpha"),
    ],
)
def test_invalid_arguments_are_rejected(kwargs: dict[str, float], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        equivalence_test([0.5, 0.6], [0.5, 0.7], **kwargs)


def test_empty_inputs_are_rejected() -> None:
    with pytest.raises(ValueError, match="non-empty"):
        equivalence_test([], [0.5], margin=0.02)


def test_gate_runs_no_equivalence_check_by_default() -> None:
    base, cand = _scores(300, shift=0.03)
    decision = PromotionGate().evaluate("r", _results(base), _results(cand))
    assert decision.equivalence is None
    assert all(c.name != "equivalence" for c in decision.checks)
    assert "TOST" not in decision.to_markdown()


def test_neutral_candidate_ships_with_the_check_and_memo_shows_the_interval() -> None:
    base, cand = _scores(300, shift=0.0)
    gate = PromotionGate(GateThresholds(min_pass_rate=0.5, equivalence_margin=0.02))
    decision = gate.evaluate("model-swap", _results(base), _results(cand))
    check = next(c for c in decision.checks if c.name == "equivalence")
    assert check.passed and check.severity == "blocker"
    assert "TOST at alpha=0.05: 90% CI=" in check.detail and "within ±0.0200" in check.detail
    assert decision.verdict == "SHIP"
    assert decision.equivalence is not None and decision.equivalence.equivalent
    memo = decision.to_markdown()
    assert "| 90% TOST interval (margin ±0.0200) | `[" in memo


def test_an_improvement_beyond_the_margin_holds_a_quality_neutral_release() -> None:
    base, cand = _scores(300, shift=0.05)
    gate = PromotionGate(GateThresholds(min_pass_rate=0.5, equivalence_margin=0.02))
    decision = gate.evaluate("r", _results(base), _results(cand))
    assert next(c for c in decision.checks if c.name == "statistical_non_regression").passed
    assert not next(c for c in decision.checks if c.name == "equivalence").passed
    assert decision.verdict == "HOLD"


def test_a_regression_beyond_the_margin_still_rolls_back() -> None:
    base, cand = _scores(300, shift=-0.05)
    gate = PromotionGate(GateThresholds(min_pass_rate=0.5, equivalence_margin=0.02))
    decision = gate.evaluate("r", _results(base), _results(cand))
    assert not next(c for c in decision.checks if c.name == "equivalence").passed
    assert decision.verdict == "ROLLBACK"


def test_check_uses_the_gate_seed_and_bootstrap_settings() -> None:
    base, cand = _scores(100, shift=0.0)
    gate = PromotionGate(GateThresholds(equivalence_margin=0.03))
    decision = gate.evaluate("r", _results(base), _results(cand), seed=7)
    expected = equivalence_test(base, cand, margin=0.03, seed=7)
    assert decision.equivalence == expected
    assert decision.equivalence.n_resamples == decision.bootstrap.n_resamples


def test_config_key_and_cli_round_trip(tmp_path: Path) -> None:
    config = GateConfig.model_validate({"thresholds": {"equivalence_margin": 0.02}})
    assert config.thresholds.equivalence_margin == 0.02
    with pytest.raises(ValueError, match="equivalence_margin"):
        GateThresholds.model_validate({"equivalence_margin": 0})

    base, cand = _scores(300, shift=0.0)
    (tmp_path / "celesta.yml").write_text(
        "pass_threshold: 0.6\nthresholds:\n  min_pass_rate: 0.5\n  equivalence_margin: 0.02\n",
        encoding="utf-8",
    )
    for name, scores in (("baseline", base), ("candidate", cand)):
        (tmp_path / f"{name}.jsonl").write_text(
            "\n".join(json.dumps({"sample_id": f"s{i}", "score": s}) for i, s in enumerate(scores)),
            encoding="utf-8",
        )
    out = tmp_path / "decision.json"
    code = main(
        [
            "gate",
            str(tmp_path / "celesta.yml"),
            str(tmp_path / "baseline.jsonl"),
            str(tmp_path / "candidate.jsonl"),
            "--json",
            str(out),
        ]
    )
    assert code == 0
    decision = json.loads(out.read_text(encoding="utf-8"))
    assert decision["equivalence"]["equivalent"] is True
    assert decision["equivalence"]["margin"] == 0.02
    assert any(c["name"] == "equivalence" and c["passed"] for c in decision["checks"])
