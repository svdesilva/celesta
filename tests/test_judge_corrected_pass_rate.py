"""Judge-corrected pass rate: CalibrationReport.correct_pass_rate and the gate option."""

from __future__ import annotations

import numpy as np
import pytest

from celesta import CalibrationReport, EvalResult, GateThresholds, PromotionGate


def _report(false_pass: float, false_fail: float) -> CalibrationReport:
    return CalibrationReport(
        sample_count=200,
        pass_threshold=0.5,
        raw_agreement=0.8,
        cohens_kappa=0.6,
        pearson_r=0.7,
        spearman_rho=0.7,
        mae=0.1,
        mean_bias=0.0,
        false_pass_rate=false_pass,
        false_fail_rate=false_fail,
        ece=0.05,
        is_trustworthy=True,
    )


def _results(prefix: str, scores: list[float], threshold: float = 0.7) -> list[EvalResult]:
    return [
        EvalResult(
            sample_id=f"{prefix}{i}",
            rubric_name="r",
            rubric_version="1",
            overall_score=s,
            passed=s >= threshold,
            veto_triggered=False,
            confidence=1.0,
            criteria=[],
        )
        for i, s in enumerate(scores)
    ]


def test_perfect_judge_leaves_rate_unchanged() -> None:
    assert _report(0.0, 0.0).correct_pass_rate(0.83) == pytest.approx(0.83)


def test_correction_inverts_the_judge_error_model() -> None:
    fp, ff, true = 0.2, 0.1, 0.7
    observed = true * (1 - ff) + (1 - true) * fp
    assert _report(fp, ff).correct_pass_rate(observed) == pytest.approx(true)


def test_lenient_judge_correction_lowers_a_typical_rate() -> None:
    # The correction moves rates away from fp / (fp + ff) (here 0.857): below it, down.
    assert _report(0.3, 0.05).correct_pass_rate(0.80) == pytest.approx(0.5 / 0.65, abs=1e-6)


def test_correction_is_clipped_to_unit_interval() -> None:
    report = _report(0.3, 0.1)
    assert report.correct_pass_rate(0.1) == 0.0
    assert _report(0.0, 0.3).correct_pass_rate(0.9) == 1.0


def test_chance_level_judge_returns_none() -> None:
    assert _report(0.5, 0.5).correct_pass_rate(0.6) is None
    assert _report(0.7, 0.4).correct_pass_rate(0.6) is None


def test_observed_rate_out_of_range_is_rejected() -> None:
    with pytest.raises(ValueError, match="observed_pass_rate"):
        _report(0.1, 0.1).correct_pass_rate(1.2)


def _gate_inputs() -> tuple[list[EvalResult], list[EvalResult]]:
    # 164 of 200 candidate samples pass (82%); the baseline scores the same, so the
    # statistical check passes and only the pass-rate check is under test.
    rng = np.random.default_rng(3)
    scores = rng.permutation([0.85] * 164 + [0.5] * 36).tolist()
    return _results("b", scores), _results("c", scores)


def test_gate_reports_corrected_rate_but_uses_observed_by_default() -> None:
    base, cand = _gate_inputs()
    calibration = _report(0.3, 0.05)
    decision = PromotionGate(GateThresholds(min_pass_rate=0.8)).evaluate(
        "r", base, cand, calibration=calibration
    )
    observed = decision.candidate_pass_rate
    assert decision.judge_corrected_pass_rate == calibration.correct_pass_rate(observed)
    check = next(c for c in decision.checks if c.name == "rubric_pass_rate")
    assert check.passed == (observed >= 0.8)
    assert "Judge-corrected" not in check.detail
    assert "Judge-corrected pass rate" in decision.to_markdown()


def test_gate_option_gates_on_corrected_rate() -> None:
    base, cand = _gate_inputs()
    calibration = _report(0.4, 0.05)
    thresholds = GateThresholds(min_pass_rate=0.8, correct_pass_rate_for_judge=True)
    decision = PromotionGate(thresholds).evaluate("r", base, cand, calibration=calibration)
    assert decision.candidate_pass_rate == pytest.approx(0.82)
    assert decision.judge_corrected_pass_rate == pytest.approx(0.42 / 0.55, abs=1e-6)
    check = next(c for c in decision.checks if c.name == "rubric_pass_rate")
    assert not check.passed
    assert "Judge-corrected pass rate" in check.detail
    assert decision.verdict == "HOLD"


def test_gate_option_fails_closed_for_chance_level_judge() -> None:
    base, cand = _gate_inputs()
    thresholds = GateThresholds(min_pass_rate=0.5, correct_pass_rate_for_judge=True)
    decision = PromotionGate(thresholds).evaluate("r", base, cand, calibration=_report(0.5, 0.5))
    check = next(c for c in decision.checks if c.name == "rubric_pass_rate")
    assert decision.judge_corrected_pass_rate is None
    assert not check.passed
    assert "no better than chance" in check.detail


def test_gate_without_calibration_has_no_corrected_rate() -> None:
    base, cand = _gate_inputs()
    thresholds = GateThresholds(correct_pass_rate_for_judge=True)
    decision = PromotionGate(thresholds).evaluate("r", base, cand)
    assert decision.judge_corrected_pass_rate is None
    assert "Judge-corrected" not in decision.to_markdown()
