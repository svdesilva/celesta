"""Bootstrap confidence intervals on the calibration report and the `celesta calibrate` flag."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from celesta import CalibrationPair, JudgeCalibrator, MetricInterval
from celesta.calibration import _bootstrap_metrics, _compute_ece
from celesta.cli import main


def _pairs(n: int, spread: float, seed: int = 0) -> list[CalibrationPair]:
    """A calibrated judge: confidence p ~ Beta(spread, spread), human pass ~ Bernoulli(p).

    Small ``spread`` gives confident, decisive scores (high kappa); ``spread=1`` gives
    uniform scores and a borderline kappa. Pairs are scored at ``pass_threshold=0.5``.
    """
    rng = np.random.default_rng(seed)
    p = rng.beta(spread, spread, n)
    human = (rng.uniform(size=n) < p).astype(float)
    return [
        CalibrationPair(
            sample_id=f"s{i}",
            human_score=float(human[i]),
            judge_score=float(p[i]),
            judge_confidence=float(p[i]),
        )
        for i in range(n)
    ]


def _calibrator(**kwargs: int | float) -> JudgeCalibrator:
    return JudgeCalibrator(pass_threshold=0.5, **kwargs)


def test_no_intervals_without_bootstrap() -> None:
    report = _calibrator().evaluate(_pairs(100, 0.3))
    assert report.intervals == []
    assert report.interval("cohens_kappa") is None


def test_intervals_cover_the_point_estimates() -> None:
    pairs = _pairs(200, 0.3)
    report = _calibrator(n_bootstrap=300).evaluate(pairs)
    assert [i.metric for i in report.intervals] == [
        "cohens_kappa",
        "ece",
        "false_pass_rate",
        "false_fail_rate",
    ]
    for iv in report.intervals:
        assert isinstance(iv, MetricInterval)
        assert iv.alpha == 0.05 and iv.n_resamples == 300
        assert iv.ci_low < iv.ci_high, f"{iv.metric} interval has no width"
        if iv.metric != "ece":  # ECE is biased upward, so its interval can sit above the estimate
            assert iv.ci_low <= iv.estimate <= iv.ci_high
    kappa = report.interval("cohens_kappa")
    assert kappa is not None and kappa.estimate == report.cohens_kappa
    ece = report.interval("ece")
    assert ece is not None and ece.estimate == report.ece


def test_report_without_bootstrap_is_unchanged() -> None:
    pairs = _pairs(150, 0.3)
    plain = _calibrator().evaluate(pairs)
    boot = _calibrator(n_bootstrap=100).evaluate(pairs)
    assert boot.model_dump(exclude={"intervals", "warnings"}) == plain.model_dump(
        exclude={"intervals", "warnings"}
    )
    assert boot.is_trustworthy == plain.is_trustworthy


def test_intervals_are_deterministic_for_a_seed_and_narrow_with_more_pairs() -> None:
    small = _calibrator(n_bootstrap=200, seed=1).evaluate(_pairs(40, 0.3))
    again = _calibrator(n_bootstrap=200, seed=1).evaluate(_pairs(40, 0.3))
    assert small.intervals == again.intervals
    large = _calibrator(n_bootstrap=200, seed=1).evaluate(_pairs(800, 0.3))
    for metric in ("cohens_kappa", "ece"):
        s, b = small.interval(metric), large.interval(metric)
        assert s is not None and b is not None
        assert (b.ci_high - b.ci_low) < (s.ci_high - s.ci_low)


def test_resampled_ece_matches_the_point_estimate_on_the_identity_resample() -> None:
    """The bootstrap's bincount ECE uses the same bins as `_compute_ece`."""
    rng = np.random.default_rng(3)
    confs = np.round(rng.uniform(size=500), 1)  # many values exactly on bin edges
    y = (rng.uniform(size=500) < confs).astype(int)
    point, _ = _compute_ece(y, confs, 10)

    class _Identity:
        def integers(self, low: int, high: int, size: int) -> np.ndarray:
            return np.arange(size)

    draws = _bootstrap_metrics(
        y,
        (confs >= 0.5).astype(int),
        confs,
        n_bins=10,
        n_resamples=1,
        rng=_Identity(),  # type: ignore[arg-type]
    )
    assert draws["ece"][0] == pytest.approx(point)


def test_straddling_interval_warns_that_the_verdict_is_not_settled() -> None:
    # A borderline judge: kappa about 0.60 on 120 pairs.
    report = _calibrator(n_bootstrap=300).evaluate(_pairs(120, 0.5))
    kappa = report.interval("cohens_kappa")
    assert kappa is not None and kappa.ci_low < 0.6 < kappa.ci_high, kappa
    assert any("includes min_kappa (0.600)" in w and "not settled" in w for w in report.warnings)


def test_clear_verdict_has_no_settledness_warning() -> None:
    report = _calibrator(n_bootstrap=200).evaluate(_pairs(600, 0.1))
    assert report.is_trustworthy
    assert not any("not settled" in w for w in report.warnings)


def test_invalid_bootstrap_settings_are_rejected() -> None:
    with pytest.raises(ValueError, match="n_bootstrap"):
        JudgeCalibrator(n_bootstrap=-1)
    with pytest.raises(ValueError, match="bootstrap_alpha"):
        JudgeCalibrator(bootstrap_alpha=1.0)


def test_cli_prints_intervals_with_bootstrap_flag(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "pairs.json"
    path.write_text(
        json.dumps([p.model_dump() for p in _pairs(600, 0.1)]),
        encoding="utf-8",
    )
    assert main(["calibrate", str(path), "--threshold", "0.5", "--bootstrap", "100"]) == 0
    out = capsys.readouterr().out
    assert "95% bootstrap CI (100 resamples)" in out
    assert "cohens_kappa=[" in out and "ece=[" in out
    assert main(["calibrate", str(path), "--threshold", "0.5"]) == 0
    assert "bootstrap CI" not in capsys.readouterr().out
