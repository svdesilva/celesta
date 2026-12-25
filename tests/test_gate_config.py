"""Tests for the `celesta.yml` gate config schema (`GateConfig`)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from celesta import GateConfig, GateThresholds
from celesta.gates import format_config_errors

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


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ({"releese": "x"}, "releese: unknown key (did you mean 'release'?)"),
        (
            {"thresholds": {"min_pass_rat": 0.8}},
            "thresholds.min_pass_rat: unknown key (did you mean 'min_pass_rate'?)",
        ),
        ({"min_pass_rate": 0.8}, "min_pass_rate: unknown key (it belongs under 'thresholds')"),
        (
            {"thresholds": {"seed": 1}},
            "thresholds.seed: unknown key (it is a top-level key, not a threshold)",
        ),
        (
            {"thresholds": {"max_regression": -0.02}},
            "thresholds.max_regression: must be >= 0 (got -0.02)",
        ),
        (
            {"thresholds": {"max_p95_latency_ms": 0}},
            "thresholds.max_p95_latency_ms: must be > 0 (got 0)",
        ),
        ({"thresholds": {"min_power": 1.0}}, "thresholds.min_power: must be < 1 (got 1.0)"),
        ({"pass_threshold": 1.5}, "pass_threshold: must be <= 1 (got 1.5)"),
        ({"pass_threshold": "high"}, "pass_threshold: must be a number (got 'high')"),
        ({"seed": "x"}, "seed: must be an integer (got 'x')"),
        (
            {"thresholds": {"max_policy_denies": 1.5}},
            "thresholds.max_policy_denies: must be an integer (got 1.5)",
        ),
        (
            {"thresholds": {"require_calibrated_judge": "maybe"}},
            "thresholds.require_calibrated_judge: must be true or false (got 'maybe')",
        ),
        ({"release": ""}, "release: must not be empty"),
        ({"thresholds": [1]}, "thresholds: must be a mapping of keys to values (got list)"),
        (["a"], "top level: must be a mapping of keys to values (got list)"),
    ],
)
def test_format_config_errors_explains_each_problem(raw: object, expected: str) -> None:
    with pytest.raises(ValidationError) as info:
        GateConfig.model_validate(raw)
    assert format_config_errors(info.value) == [expected]


def test_format_config_errors_lists_valid_keys_when_nothing_is_close() -> None:
    with pytest.raises(ValidationError) as info:
        GateConfig.model_validate({"thresholds": {"zzz": 1}})
    (line,) = format_config_errors(info.value)
    assert line.startswith("thresholds.zzz: unknown key (valid keys: ")
    assert all(name in line for name in GateThresholds.model_fields)


def test_format_config_errors_reports_every_problem_in_the_file() -> None:
    with pytest.raises(ValidationError) as info:
        GateConfig.model_validate(
            {"releese": "x", "thresholds": {"min_pass_rat": 0.8, "max_regression": -0.02}}
        )
    lines = format_config_errors(info.value)
    assert len(lines) == 3
    assert all(":" in line for line in lines)
