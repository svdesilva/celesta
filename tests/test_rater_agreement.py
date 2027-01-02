"""Tests for inter-rater agreement: Krippendorff's alpha, Fleiss' kappa and the calibrator."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from celesta import CalibrationPair, JudgeCalibrator, RaterAgreement, rater_agreement
from celesta.calibration import _fleiss_kappa, _krippendorff_alpha
from celesta.cli import load_rater_scores, main

# Krippendorff (2011), "Computing Krippendorff's Alpha-Reliability", the three-coder,
# fifteen-unit example (also on Wikipedia): nominal alpha 0.691, interval alpha 0.811.
_ = None
CODER_A = [_, _, _, _, _, 3, 4, 1, 2, 1, 1, 3, 3, _, 3]
CODER_B = [1, _, 2, 1, 3, 3, 4, 3, _, _, _, _, _, _, _]
CODER_C = [_, _, 2, 1, 3, 4, 4, _, 2, 1, 1, 3, 3, _, 4]
KRIPPENDORFF_UNITS = [
    [v for v in column if v is not None] for column in zip(CODER_A, CODER_B, CODER_C, strict=True)
]

# Fleiss (1971) as tabulated on Wikipedia: 10 subjects, 14 raters, 5 categories, kappa 0.210.
FLEISS_TABLE = np.array(
    [
        [0, 0, 0, 0, 14],
        [0, 2, 6, 4, 2],
        [0, 0, 3, 5, 6],
        [0, 3, 9, 2, 0],
        [2, 2, 8, 1, 1],
        [7, 7, 0, 0, 0],
        [3, 2, 6, 3, 0],
        [2, 5, 3, 2, 2],
        [6, 5, 2, 1, 0],
        [0, 2, 2, 3, 7],
    ],
    dtype=float,
)


def test_krippendorff_alpha_matches_the_published_example() -> None:
    assert _krippendorff_alpha(KRIPPENDORFF_UNITS, "nominal") == pytest.approx(0.691, abs=5e-4)
    assert _krippendorff_alpha(KRIPPENDORFF_UNITS, "interval") == pytest.approx(0.811, abs=5e-4)


def test_fleiss_kappa_matches_the_published_example() -> None:
    assert _fleiss_kappa(FLEISS_TABLE) == pytest.approx(0.210, abs=5e-4)


def test_fleiss_kappa_equals_cohens_kappa_for_two_raters() -> None:
    # Two raters on binary labels: Fleiss' kappa should agree with Cohen's kappa (Fleiss
    # uses a pooled marginal, so the match is only exact when both raters have the same
    # marginal, which this symmetric table arranges).
    table = np.array([[2, 0]] * 6 + [[0, 2]] * 6 + [[1, 1]] * 4, dtype=float)
    po = 12 / 16
    pe = 0.5**2 + 0.5**2
    assert _fleiss_kappa(table) == pytest.approx((po - pe) / (1 - pe))


def test_alpha_is_one_for_perfect_agreement_and_near_zero_for_noise() -> None:
    assert _krippendorff_alpha([[1, 1, 1], [2, 2], [3, 3, 3, 3]], "nominal") == 1.0
    assert _krippendorff_alpha([[1, 1, 1], [2, 2], [3, 3, 3, 3]], "interval") == 1.0
    rng = np.random.default_rng(0)
    noise = [list(rng.integers(0, 2, size=3)) for _ in range(500)]
    assert abs(_krippendorff_alpha(noise, "nominal")) < 0.1


def test_alpha_handles_identical_values_and_skips_single_ratings() -> None:
    assert _krippendorff_alpha([[1, 1], [1, 1, 1]], "nominal") == 1.0
    assert _krippendorff_alpha([[1], [2], [3]], "nominal") == 0.0


def _ratings(rng: np.random.Generator, n: int, noise: float) -> dict[str, dict[str, float]]:
    """Three raters scoring ``n`` samples around a shared true score with ``noise``."""
    out: dict[str, dict[str, float]] = {}
    for i in range(n):
        truth = float(rng.uniform(0.2, 1.0))
        out[f"s{i}"] = {
            rater: float(np.clip(truth + rng.normal(0.0, noise), 0.0, 1.0))
            for rater in ("ann", "bo", "cy")
        }
    return out


def test_rater_agreement_reports_counts_and_both_alphas() -> None:
    ratings = _ratings(np.random.default_rng(1), 120, noise=0.03)
    ratings["s0"] = {"ann": 0.9}  # a single rating carries no agreement information
    ratings["s1"].pop("cy")  # a missing rating is fine: alpha handles unequal unit sizes
    agreement = rater_agreement(ratings, pass_threshold=0.6)

    assert isinstance(agreement, RaterAgreement)
    assert agreement.sample_count == 119
    assert agreement.rater_count == 3
    assert agreement.rating_count == 119 * 3 - 1
    assert agreement.fleiss_kappa is None  # unit sizes differ, so Fleiss' kappa is undefined
    assert agreement.alpha_nominal > 0.8 and agreement.alpha_interval > 0.9
    assert agreement.raw_agreement > 0.9
    assert agreement.reliable and agreement.min_alpha == 0.667


def test_rater_agreement_fleiss_when_every_sample_has_the_same_raters() -> None:
    agreement = rater_agreement(_ratings(np.random.default_rng(2), 80, noise=0.05))
    assert agreement.fleiss_kappa is not None
    # On binary labels with the same number of raters per unit, Fleiss' kappa and nominal
    # alpha differ only by alpha's small-sample correction.
    assert agreement.fleiss_kappa == pytest.approx(agreement.alpha_nominal, abs=0.02)


def test_noisy_raters_are_unreliable() -> None:
    agreement = rater_agreement(_ratings(np.random.default_rng(3), 150, noise=0.35))
    assert agreement.alpha_nominal < 0.667
    assert not agreement.reliable


def test_rater_agreement_validates_input() -> None:
    with pytest.raises(ValueError, match="two or more ratings"):
        rater_agreement({"s1": {"ann": 0.5}})
    with pytest.raises(ValueError, match="not in \\[0, 1\\]"):
        rater_agreement({"s1": {"ann": 0.5, "bo": 1.5}})
    with pytest.raises(ValueError, match="pass_threshold"):
        rater_agreement({"s1": {"ann": 0.5, "bo": 0.6}}, pass_threshold=2.0)
    with pytest.raises(ValueError, match="min_alpha"):
        rater_agreement({"s1": {"ann": 0.5, "bo": 0.6}}, min_alpha=-1.0)


def _pairs(ratings: dict[str, dict[str, float]], rng: np.random.Generator) -> list[CalibrationPair]:
    pairs = []
    for sample_id, by_rater in ratings.items():
        human = float(np.mean(list(by_rater.values())))
        judge = float(np.clip(human + rng.normal(0.0, 0.05), 0.0, 1.0))
        pairs.append(CalibrationPair(sample_id=sample_id, human_score=human, judge_score=judge))
    return pairs


def test_calibrator_attaches_agreement_and_warns_only_when_raters_disagree() -> None:
    rng = np.random.default_rng(4)
    good = _ratings(rng, 100, noise=0.03)
    report = JudgeCalibrator(pass_threshold=0.6).evaluate(_pairs(good, rng), rater_scores=good)
    assert report.rater_agreement is not None and report.rater_agreement.reliable
    assert not any("Human raters" in w for w in report.warnings)

    noisy = _ratings(rng, 100, noise=0.35)
    report = JudgeCalibrator(pass_threshold=0.6).evaluate(_pairs(noisy, rng), rater_scores=noisy)
    assert report.rater_agreement is not None and not report.rater_agreement.reliable
    assert any("Human raters agree only weakly" in w for w in report.warnings)
    # Weak labels are a warning about the standard, not a verdict on the judge.
    assert report.is_trustworthy == (
        report.cohens_kappa >= 0.6 and report.ece <= 0.12 and report.false_pass_rate <= 0.15
    )


def test_calibrator_warns_when_rated_samples_are_not_the_calibration_set() -> None:
    rng = np.random.default_rng(5)
    ratings = _ratings(rng, 30, noise=0.03)
    pairs = [
        CalibrationPair(sample_id=f"other{i}", human_score=0.9, judge_score=0.9) for i in range(20)
    ]
    report = JudgeCalibrator().evaluate(pairs, rater_scores=ratings)
    assert any("None of the multiply-rated samples" in w for w in report.warnings)


def test_calibrator_without_raters_is_unchanged() -> None:
    rng = np.random.default_rng(6)
    pairs = _pairs(_ratings(rng, 40, noise=0.03), rng)
    assert JudgeCalibrator().evaluate(pairs).rater_agreement is None


def test_load_rater_scores_accepts_json_and_jsonl(tmp_path: Path) -> None:
    rows = [
        {"sample_id": "s1", "rater": "ann", "score": 0.9},
        {"sample_id": "s1", "rater_id": "bo", "human_score": 0.7, "note": "ignored"},
        {"sample_id": "s2", "rater": "ann", "score": 0.2},
    ]
    as_json = tmp_path / "r.json"
    as_json.write_text(json.dumps(rows), encoding="utf-8")
    as_jsonl = tmp_path / "r.jsonl"
    as_jsonl.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    expected = {"s1": {"ann": 0.9, "bo": 0.7}, "s2": {"ann": 0.2}}
    assert load_rater_scores(as_json) == expected
    assert load_rater_scores(as_jsonl) == expected


def test_load_rater_scores_rejects_bad_files(tmp_path: Path) -> None:
    empty = tmp_path / "empty.json"
    empty.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="empty"):
        load_rater_scores(empty)
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps([{"sample_id": "s1", "rater": "ann", "score": 2}]), encoding="utf-8")
    with pytest.raises(ValueError, match="record 1 is invalid"):
        load_rater_scores(bad)
    twice = tmp_path / "twice.json"
    twice.write_text(
        json.dumps([{"sample_id": "s1", "rater": "ann", "score": 0.5}] * 2), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="more than once"):
        load_rater_scores(twice)


def test_cli_calibrate_reports_rater_agreement(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rng = np.random.default_rng(7)
    ratings = _ratings(rng, 60, noise=0.03)
    pairs_path = tmp_path / "pairs.json"
    pairs = []
    for sample_id, by_rater in ratings.items():
        passed = float(np.mean(list(by_rater.values()))) >= 0.6
        pairs.append(
            {
                "sample_id": sample_id,
                "human_score": 0.9 if passed else 0.1,
                "judge_score": 0.9 if passed else 0.1,
                "judge_confidence": 0.97 if passed else 0.03,
            }
        )
    pairs_path.write_text(json.dumps(pairs), encoding="utf-8")
    raters_path = tmp_path / "raters.json"
    raters_path.write_text(
        json.dumps(
            [
                {"sample_id": sid, "rater": rater, "score": score}
                for sid, by_rater in ratings.items()
                for rater, score in by_rater.items()
            ]
        ),
        encoding="utf-8",
    )
    code = main(["calibrate", str(pairs_path), "--threshold", "0.6", "--raters", str(raters_path)])
    out = capsys.readouterr().out
    assert code == 0
    assert "Human raters (3 raters, 60 samples with >= 2 ratings): reliable" in out
    assert "alpha_nominal=" in out and "fleiss_kappa=0." in out

    assert main(["calibrate", str(pairs_path), "--raters", str(tmp_path / "missing.json")]) == 2
    assert "celesta calibrate:" in capsys.readouterr().err
