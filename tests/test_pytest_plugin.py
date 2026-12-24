"""Tests for the celesta pytest plugin: `assert_ship`, `ShipGate` and `--celesta-gate`."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pytest

from celesta import EvalResult, GateConfig, GateThresholds
from celesta.pytest_plugin import ShipGate, ShipGateError, assert_ship

pytest_plugins = ["pytester"]
# The inner runs only need this plugin; skip pytest-asyncio and its config warning.
_ARGS = ("-p", "no:asyncio")


def _results(scores: Sequence[float], threshold: float = 0.6) -> list[EvalResult]:
    return [
        EvalResult(
            sample_id=f"s{i}",
            rubric_name="ticket-summary",
            rubric_version="1",
            overall_score=float(s),
            passed=s >= threshold,
            veto_triggered=False,
            confidence=1.0,
            criteria=[],
        )
        for i, s in enumerate(scores)
    ]


rng = np.random.default_rng(7)
BASE = np.clip(rng.normal(0.80, 0.05, 200), 0, 1)
SAME = _results(BASE)
WORSE = _results(np.clip(BASE - 0.15 + rng.normal(0, 0.05, 200), 0, 1))


def test_assert_ship_passes_on_ship() -> None:
    decision = ShipGate().evaluate(SAME, SAME)
    assert decision.verdict == "SHIP"
    assert_ship(decision)


def test_assert_ship_reports_failed_checks_and_memo() -> None:
    decision = ShipGate().evaluate(SAME, WORSE, release_name="summarizer-v3")
    with pytest.raises(ShipGateError) as info:
        assert_ship(decision)
    message = str(info.value)
    assert message.startswith(f"celesta gate: {decision.verdict} for summarizer-v3")
    assert "statistical_non_regression [blocker]" in message
    assert "# Launch Gate Decision Memo" in message
    assert info.value.decision is decision
    assert isinstance(info.value, AssertionError)


def test_assert_ship_without_memo() -> None:
    decision = ShipGate().evaluate(SAME, WORSE)
    with pytest.raises(ShipGateError) as info:
        assert_ship(decision, memo=False)
    assert "Decision Memo" not in str(info.value)


def test_ship_gate_uses_config_release_seed_and_thresholds() -> None:
    config = GateConfig(release="r1", seed=3, thresholds=GateThresholds(min_lift=0.01))
    decision = ShipGate(config).evaluate(SAME, SAME)
    assert decision.release_name == "r1"
    assert decision.verdict == "HOLD"  # zero lift < min_lift
    other_seed = ShipGate(GateConfig(seed=4)).evaluate(SAME, WORSE)
    same_seed = ShipGate(GateConfig(seed=3)).evaluate(SAME, WORSE)
    assert ShipGate(config).evaluate(SAME, WORSE).bootstrap == same_seed.bootstrap
    assert other_seed.bootstrap.ci_low != same_seed.bootstrap.ci_low


_TEST_FILE = """
from celesta import EvalResult
from celesta.pytest_plugin import assert_ship


def _r(scores):
    return [
        EvalResult(sample_id=f"s{i}", rubric_name="r", rubric_version="1",
                   overall_score=s, passed=s >= 0.6, veto_triggered=False,
                   confidence=1.0, criteria=[])
        for i, s in enumerate(scores)
    ]


def test_release(celesta_gate, celesta_gate_config):
    scores = [0.7, 0.8, 0.9, 0.75] * 10
    decision = celesta_gate.evaluate(_r(scores), _r(scores))
    assert decision.release_name == celesta_gate_config.release
    assert_ship(decision)
"""


def test_fixture_defaults_without_flag(pytester: pytest.Pytester) -> None:
    pytester.makepyfile(_TEST_FILE)
    result = pytester.runpytest(*_ARGS)
    result.assert_outcomes(passed=1)
    assert "celesta gate config" not in result.stdout.str()


def test_flag_loads_config(pytester: pytest.Pytester) -> None:
    pytester.makefile(".yml", celesta="release: from-flag\nthresholds:\n  min_lift: 0.01\n")
    pytester.makepyfile(_TEST_FILE)
    result = pytester.runpytest(*_ARGS, "--celesta-gate", "celesta.yml")
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        ["celesta gate config: celesta.yml", "*celesta gate: HOLD for from-flag*"]
    )


def test_ini_key_loads_config(pytester: pytest.Pytester) -> None:
    pytester.makefile(".yml", gate="release: from-ini\n")
    pytester.makeini("[pytest]\ncelesta_gate = gate.yml\n")
    pytester.makepyfile(
        "def test_cfg(celesta_gate_config):\n    assert celesta_gate_config.release == 'from-ini'\n"
    )
    result = pytester.runpytest(*_ARGS)
    result.assert_outcomes(passed=1)


def test_bad_config_is_usage_error(pytester: pytest.Pytester) -> None:
    pytester.makefile(".yml", celesta="thresholds:\n  min_pass_rat: 0.9\n")
    pytester.makepyfile("def test_x():\n    pass\n")
    result = pytester.runpytest(*_ARGS, "--celesta-gate", "celesta.yml")
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines(
        ["*celesta: cannot load gate config celesta.yml*", "thresholds.min_pass_rat"]
    )


def test_missing_config_is_usage_error(pytester: pytest.Pytester) -> None:
    pytester.makepyfile("def test_x():\n    pass\n")
    result = pytester.runpytest(*_ARGS, "--celesta-gate", "nope.yml")
    assert result.ret == pytest.ExitCode.USAGE_ERROR
