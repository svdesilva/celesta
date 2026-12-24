"""Tests for the `celesta.yml` gate config schema (`GateConfig`)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from celesta import GateConfig, GateThresholds

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "docs" / "schemas" / "celesta-gate.schema.json"


def _load(tmp_path: Path, text: str) -> GateConfig:
    path = tmp_path / "celesta.yml"
    path.write_text(text, encoding="utf-8")
    return GateConfig.from_yaml(path)


def test_committed_schema_matches_model() -> None:
    committed = json.loads(SCHEMA.read_text(encoding="utf-8"))
    assert committed == GateConfig.model_json_schema(), (
        "Regenerate docs/schemas/celesta-gate.schema.json (see docs/gate-config.md)."
    )


def test_schema_forbids_unknown_keys_at_every_level() -> None:
    schema = GateConfig.model_json_schema()
    assert schema["additionalProperties"] is False
    assert schema["$defs"]["GateThresholds"]["additionalProperties"] is False


def test_example_config_loads() -> None:
    config = GateConfig.from_yaml(ROOT / "examples" / "gate" / "celesta.yml")
    assert config.release == "summarizer-v2"
    assert config.pass_threshold == 0.6
    assert config.thresholds.min_pass_rate == 0.85
    assert config.thresholds.max_p95_latency_ms == 2500


def test_empty_file_gives_defaults(tmp_path: Path) -> None:
    config = _load(tmp_path, "")
    assert config == GateConfig()
    assert config.thresholds == GateThresholds()
    assert (config.release, config.pass_threshold, config.seed) == ("candidate", 0.75, 42)


def test_json_config_is_accepted(tmp_path: Path) -> None:
    config = _load(tmp_path, json.dumps({"thresholds": {"max_mean_cost_usd": 0.01}}))
    assert config.thresholds.max_mean_cost_usd == 0.01


@pytest.mark.parametrize(
    ("text", "location"),
    [
        ("releese: typo\n", "releese"),
        ("thresholds:\n  min_pass: 0.8\n", "min_pass"),
        ("pass_threshold: high\n", "pass_threshold"),
        ("pass_threshold: 1.5\n", "pass_threshold"),
        ("thresholds:\n  min_pass_rate: 1.2\n", "min_pass_rate"),
        ("thresholds:\n  max_regression: -0.02\n", "max_regression"),
        ("thresholds:\n  max_p95_latency_ms: 0\n", "max_p95_latency_ms"),
        ("thresholds:\n  max_policy_denies: -1\n", "max_policy_denies"),
        ("release: ''\n", "release"),
        ("- a\n- b\n", "GateConfig"),
    ],
)
def test_invalid_config_is_rejected(tmp_path: Path, text: str, location: str) -> None:
    with pytest.raises(ValidationError, match=location):
        _load(tmp_path, text)


def test_thresholds_reject_unknown_fields_in_python_too() -> None:
    with pytest.raises(ValidationError, match="max_regresion"):
        GateThresholds.model_validate({"max_regresion": 0.5})
