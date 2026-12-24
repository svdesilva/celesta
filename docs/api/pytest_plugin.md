# `celesta.pytest_plugin`

Gate a release from your test suite. Installing celesta registers this pytest plugin
automatically, so there is nothing to add to `conftest.py`. It gives you:

- `assert_ship(decision)`: fails the test unless the verdict is `SHIP`. The failure message
  names each failed check with its detail and appends the decision memo (`memo=False` to
  leave it out). It raises `ShipGateError`, an `AssertionError` that keeps the decision on
  `.decision`.
- the `celesta_gate` fixture: a `ShipGate`, which runs `PromotionGate` with the thresholds,
  release name and seed of your [gate config](../gate-config.md). `celesta_gate_config` gives
  the `GateConfig` itself.
- `--celesta-gate PATH`: the `celesta.yml` the fixtures use. You can set it once in your pytest
  config instead, as `celesta_gate = celesta.yml` (relative to the rootdir). The flag wins
  over the ini key, and with neither the fixtures use the `GateConfig` defaults. A missing
  file or an invalid key stops the run with a usage error before any test runs.

So the same `celesta.yml` drives both `celesta gate` in CI and the gate in your tests.

## In a test suite

```text
# test_release.py
from celesta.pytest_plugin import assert_ship


def test_candidate_ships(celesta_gate):
    baseline, candidate = run_my_evals()  # lists of celesta.EvalResult
    assert_ship(celesta_gate.evaluate(baseline, candidate))
```

```bash
pytest --celesta-gate celesta.yml
```

## Usage

`assert_ship` and `ShipGate` also work outside a fixture:

```python
import numpy as np

from celesta import EvalResult, GateConfig, GateThresholds
from celesta.pytest_plugin import ShipGate, ShipGateError, assert_ship

rng = np.random.default_rng(0)


def results(scores):
    return [
        EvalResult(
            sample_id=f"s{i}",
            rubric_name="ticket-summary",
            rubric_version="1.2.0",
            overall_score=float(s),
            passed=s >= 0.6,
            veto_triggered=False,
            confidence=1.0,
            criteria=[],
        )
        for i, s in enumerate(scores)
    ]


base = np.clip(rng.normal(0.80, 0.08, 200), 0, 1)
gate = ShipGate(GateConfig(release="summarizer-v2", thresholds=GateThresholds(min_pass_rate=0.85)))

better = np.clip(base + rng.normal(0.01, 0.03, 200), 0, 1)
worse = np.clip(base - 0.1 + rng.normal(0, 0.03, 200), 0, 1)

assert_ship(gate.evaluate(results(base), results(better)))

try:
    assert_ship(gate.evaluate(results(base), results(worse)), memo=False)
except ShipGateError as exc:
    print(exc)
    # celesta gate: ROLLBACK for summarizer-v2, expected SHIP
    #   - statistical_non_regression [blocker]: Delta=-0.10.., 95% CI=[...] ...
```

## Reference

::: celesta.pytest_plugin
