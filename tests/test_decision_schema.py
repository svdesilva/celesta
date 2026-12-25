"""The published JSON Schema for `GateDecision` (what `celesta gate --json` writes)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from celesta import GateDecision
from celesta.cli import main

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "docs" / "schemas" / "celesta-gate-decision.schema.json"
EXAMPLE = ROOT / "examples" / "gate"

_TYPES: dict[str, type | tuple[type, ...]] = {
    "object": dict,
    "array": list,
    "string": str,
    "number": (int, float),
    "integer": int,
    "boolean": bool,
    "null": type(None),
}


def _check(value: Any, schema: dict[str, Any], defs: dict[str, Any], path: str) -> list[str]:
    """Validate ``value`` against the subset of JSON Schema that pydantic emits.

    Covers ``$ref``, ``anyOf``, ``enum``, ``const``, ``type``, ``properties``, ``required``,
    ``additionalProperties`` and ``items``, which is all the decision schema uses. A full
    validator (``jsonschema``) is deliberately not a test dependency.
    """
    if "$ref" in schema:
        name = schema["$ref"].rsplit("/", 1)[-1]
        return _check(value, defs[name], defs, path)
    if "anyOf" in schema:
        branches = [_check(value, s, defs, path) for s in schema["anyOf"]]
        return [] if any(not b for b in branches) else [f"{path}: matches no anyOf branch"]
    errors: list[str] = []
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: {value!r} not in {schema['enum']}")
    if "const" in schema and value != schema["const"]:
        errors.append(f"{path}: {value!r} != {schema['const']!r}")
    if "type" in schema:
        expected = _TYPES[schema["type"]]
        if isinstance(value, bool) and schema["type"] in {"number", "integer"}:
            errors.append(f"{path}: bool is not a {schema['type']}")
        elif not isinstance(value, expected):
            errors.append(f"{path}: {type(value).__name__} is not {schema['type']}")
    if isinstance(value, dict) and "properties" in schema:
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{path}: missing required {key!r}")
        for key, item in value.items():
            if key in schema["properties"]:
                errors.extend(_check(item, schema["properties"][key], defs, f"{path}.{key}"))
            elif schema.get("additionalProperties") is False:
                errors.append(f"{path}: unexpected key {key!r}")
    if isinstance(value, list) and "items" in schema:
        for i, item in enumerate(value):
            errors.extend(_check(item, schema["items"], defs, f"{path}[{i}]"))
    return errors


def validate(document: Any, schema: dict[str, Any]) -> list[str]:
    return _check(document, schema, schema.get("$defs", {}), "$")


@pytest.fixture(scope="module")
def schema() -> dict[str, Any]:
    return json.loads(SCHEMA.read_text(encoding="utf-8"))


def test_committed_schema_matches_model(schema: dict[str, Any]) -> None:
    assert schema == GateDecision.model_json_schema(), (
        "Regenerate docs/schemas/celesta-gate-decision.schema.json (see docs/cli.md)."
    )


def test_schema_describes_itself(schema: dict[str, Any]) -> None:
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert schema["title"] == "celesta gate decision"
    assert schema["properties"]["verdict"]["enum"] == ["SHIP", "HOLD", "ROLLBACK"]
    assert {"release_name", "verdict", "checks", "bootstrap"} <= set(schema["required"])
    assert {"GateCheck", "BootstrapResult", "SegmentResult"} <= set(schema["$defs"])


def test_validator_rejects_a_broken_decision(schema: dict[str, Any]) -> None:
    good = json.loads((ROOT / "docs" / "decisions" / "v0.4.0.json").read_text(encoding="utf-8"))
    assert validate(good, schema) == []
    bad = {**good, "verdict": "MAYBE", "checks": [{"name": "x"}], "candidate_pass_rate": "high"}
    errors = validate(bad, schema)
    assert any("verdict" in e for e in errors)
    assert any("checks[0]" in e and "required" in e for e in errors)
    assert any("candidate_pass_rate" in e for e in errors)
    assert validate({"verdict": "SHIP"}, schema), "missing required keys must be reported"


@pytest.mark.parametrize("archived", sorted((ROOT / "docs" / "decisions").glob("v*.json")))
def test_archived_decisions_validate(archived: Path, schema: dict[str, Any]) -> None:
    document = json.loads(archived.read_text(encoding="utf-8"))
    assert validate(document, schema) == []


def test_cli_json_output_validates(tmp_path: Path, schema: dict[str, Any]) -> None:
    out = tmp_path / "decision.json"
    code = main(
        [
            "gate",
            str(EXAMPLE / "celesta.yml"),
            str(EXAMPLE / "baseline.jsonl"),
            str(EXAMPLE / "candidate.jsonl"),
            "--json",
            str(out),
        ]
    )
    assert code in (0, 1)
    document = json.loads(out.read_text(encoding="utf-8"))
    assert validate(document, schema) == []
    assert GateDecision.model_validate(document).verdict == document["verdict"]


def test_schema_is_documented() -> None:
    cli_page = (ROOT / "docs" / "cli.md").read_text(encoding="utf-8")
    assert "schemas/celesta-gate-decision.schema.json" in cli_page
    action_page = (ROOT / "docs" / "github-action.md").read_text(encoding="utf-8")
    assert "celesta-gate-decision.schema.json" in action_page
