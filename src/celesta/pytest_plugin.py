"""pytest plugin: gate a release from your test suite.

Installing celesta registers this plugin with pytest automatically (via the ``pytest11``
entry point). It adds:

- ``assert_ship(decision)``: fails the test with the failed checks and the decision memo
  unless the verdict is ``SHIP``.
- a ``celesta_gate`` fixture: a [`ShipGate`][celesta.pytest_plugin.ShipGate] built from a
  ``celesta.yml`` gate config, so tests and ``celesta gate`` share the same thresholds.
- a ``--celesta-gate PATH`` command-line flag (or ``celesta_gate`` ini key) naming that
  config. Without either, the fixture uses the default `GateConfig`.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from celesta.calibration import CalibrationReport
from celesta.gates import GateConfig, GateDecision, PromotionGate
from celesta.policies import PolicyReport
from celesta.rubrics import EvalResult

__all__ = ["ShipGate", "ShipGateError", "assert_ship"]

_OPTION = "celesta_gate"
_CONFIG_KEY = pytest.StashKey[GateConfig]()
_PATH_KEY = pytest.StashKey[Path | None]()


class ShipGateError(AssertionError):
    """Raised by `assert_ship` when a gate decision is not ``SHIP``.

    The decision is kept on ``.decision`` for tests that want to inspect it.
    """

    def __init__(self, message: str, decision: GateDecision) -> None:
        super().__init__(message)
        self.decision = decision


def assert_ship(decision: GateDecision, *, memo: bool = True) -> None:
    """Assert that a gate decision's verdict is ``SHIP``.

    Args:
        decision: The `GateDecision` returned by `PromotionGate.evaluate` or `ShipGate.evaluate`.
        memo: Append the full Markdown decision memo to the failure message.

    Raises:
        ShipGateError: The verdict is ``HOLD`` or ``ROLLBACK``. The message names each failed
            check with its detail.
    """
    __tracebackhide__ = True
    if decision.verdict == "SHIP":
        return
    failed = [c for c in decision.checks if not c.passed]
    lines = [f"celesta gate: {decision.verdict} for {decision.release_name}, expected SHIP"]
    lines.extend(f"  - {c.name} [{c.severity}]: {c.detail}" for c in failed)
    if memo:
        lines.extend(["", decision.to_markdown()])
    raise ShipGateError("\n".join(lines), decision)


class ShipGate:
    """A `PromotionGate` bound to a `GateConfig`'s thresholds, release name and seed."""

    def __init__(self, config: GateConfig | None = None) -> None:
        self.config = config or GateConfig()
        self.gate = PromotionGate(self.config.thresholds)

    def evaluate(
        self,
        baseline_results: Sequence[EvalResult],
        candidate_results: Sequence[EvalResult],
        *,
        release_name: str | None = None,
        policy_reports: Sequence[PolicyReport] | None = None,
        calibration: CalibrationReport | None = None,
        candidate_latencies_ms: Sequence[float] | None = None,
        candidate_costs_usd: Sequence[float] | None = None,
    ) -> GateDecision:
        """Run the gate. ``release_name`` defaults to the config's ``release``."""
        return self.gate.evaluate(
            release_name or self.config.release,
            baseline_results,
            candidate_results,
            policy_reports=policy_reports,
            calibration=calibration,
            candidate_latencies_ms=candidate_latencies_ms,
            candidate_costs_usd=candidate_costs_usd,
            seed=self.config.seed,
        )


def pytest_addoption(parser: pytest.Parser) -> None:
    """Register ``--celesta-gate`` and the ``celesta_gate`` ini key."""
    group = parser.getgroup("celesta", "celesta ship gates")
    group.addoption(
        "--celesta-gate",
        dest=_OPTION,
        metavar="PATH",
        default=None,
        help="Gate config (celesta.yml) for the celesta_gate fixture. Overrides the ini key.",
    )
    parser.addini(_OPTION, "Gate config (celesta.yml) for the celesta_gate fixture.", default="")


def pytest_configure(config: pytest.Config) -> None:
    """Load and validate the gate config once, so a bad path or key is a usage error."""
    raw: str | None = config.getoption(_OPTION)
    path: Path | None = None
    if raw:
        path = Path(raw)
    elif ini := str(config.getini(_OPTION)).strip():
        path = config.rootpath / ini
    gate_config = GateConfig()
    if path is not None:
        try:
            gate_config = GateConfig.from_yaml(path)
        except (OSError, ValueError, ValidationError, yaml.YAMLError) as exc:
            raise pytest.UsageError(f"celesta: cannot load gate config {path}: {exc}") from exc
    config.stash[_CONFIG_KEY] = gate_config
    config.stash[_PATH_KEY] = path


def pytest_report_header(config: pytest.Config) -> str | None:
    """Show which gate config the run uses, when one was given."""
    path = config.stash.get(_PATH_KEY, None)
    return f"celesta gate config: {path}" if path is not None else None


@pytest.fixture(scope="session")
def celesta_gate_config(pytestconfig: pytest.Config) -> GateConfig:
    """The `GateConfig` from ``--celesta-gate`` / the ``celesta_gate`` ini key, or defaults."""
    return pytestconfig.stash[_CONFIG_KEY]


@pytest.fixture(scope="session")
def celesta_gate(celesta_gate_config: GateConfig) -> ShipGate:
    """A `ShipGate` built from the run's gate config."""
    return ShipGate(celesta_gate_config)
