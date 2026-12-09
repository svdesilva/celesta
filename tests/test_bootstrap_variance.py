"""Bootstrap CI width on noisy vs. degenerate (constant) per-sample scores."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import numpy as np
import pytest

from celesta import bootstrap_compare

EXAMPLE_PATH = Path(__file__).resolve().parents[1] / "examples" / "end_to_end_ship_gate.py"


def _load_example() -> ModuleType:
    spec = importlib.util.spec_from_file_location("end_to_end_ship_gate", EXAMPLE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("n_candidate", [40, 35])  # paired, then unpaired
def test_bootstrap_ci_has_width_on_noisy_scores(n_candidate: int) -> None:
    rng = np.random.default_rng(123)
    base = np.clip(rng.normal(0.75, 0.08, size=40), 0.0, 1.0).tolist()
    cand = np.clip(rng.normal(0.80, 0.08, size=n_candidate), 0.0, 1.0).tolist()

    boot = bootstrap_compare(base, cand, seed=7)

    assert boot.paired is (n_candidate == 40)
    assert boot.ci_high - boot.ci_low > 0.0
    assert boot.ci_low <= boot.mean_delta <= boot.ci_high


def test_bootstrap_ci_collapses_on_constant_scores() -> None:
    # Documents the failure mode the example used to hit: constant scores give a
    # zero-width interval, which overstates certainty.
    boot = bootstrap_compare([0.76] * 12, [0.92] * 12, seed=7)
    assert boot.ci_low == pytest.approx(boot.ci_high)


def test_noisy_judge_is_deterministic_and_varies() -> None:
    example = _load_example()
    judge = example.noisy_judge(0.8, 0.1, seed=3)

    first = judge("sys", "prompt-a").score
    assert judge("sys", "prompt-a").score == first
    scores = {judge("sys", f"prompt-{i}").score for i in range(10)}
    assert len(scores) > 1
    assert all(0.0 <= s <= 1.0 for s in scores)


def test_end_to_end_example_reports_nonzero_ci_width() -> None:
    example = _load_example()
    decision, cand_results = example.build_decision()

    assert len(cand_results) == 12
    boot = decision.bootstrap
    assert boot.ci_high - boot.ci_low > 0.0
    assert boot.ci_low <= boot.mean_delta <= boot.ci_high


def test_end_to_end_example_calibration_is_realistic() -> None:
    """The demo's judge disagrees with humans at least once, so kappa is below perfect."""
    example = _load_example()
    decision, _ = example.build_decision()
    check = next(c for c in decision.checks if c.name == "judge_calibration")
    kappa = float(check.detail.split("kappa=")[1].split(",")[0])
    assert 0.6 <= kappa < 1.0
    assert check.passed
