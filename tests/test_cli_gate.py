"""Tests for `celesta gate`: config + two result files -> memo Markdown and JSON."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from celesta.cli import GateResultRecord, load_gate_results, main

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "gate"


def _write_jsonl(path: Path, rows: list[dict[str, object]]) -> Path:
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path


def _scores(seed: int, delta: float, n: int = 60) -> tuple[list[float], list[float]]:
    rng = np.random.default_rng(seed)
    base = np.clip(rng.normal(0.80, 0.08, n), 0, 1)
    cand = np.clip(base + rng.normal(delta, 0.04, n), 0, 1)
    return [round(float(s), 4) for s in base], [round(float(s), 4) for s in cand]


@pytest.fixture
def config(tmp_path: Path) -> Path:
    path = tmp_path / "celesta.yml"
    path.write_text(
        "release: test-release\npass_threshold: 0.6\nthresholds:\n  min_pass_rate: 0.8\n",
        encoding="utf-8",
    )
    return path


def _pair(tmp_path: Path, delta: float) -> tuple[Path, Path]:
    base, cand = _scores(1, delta)
    b = _write_jsonl(
        tmp_path / "baseline.jsonl",
        [{"sample_id": f"s{i}", "score": s} for i, s in enumerate(base)],
    )
    c = _write_jsonl(
        tmp_path / "candidate.jsonl",
        [{"sample_id": f"s{i}", "score": s} for i, s in enumerate(cand)],
    )
    return b, c


def test_example_ships_and_prints_markdown(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(
        [
            "gate",
            str(EXAMPLE / "celesta.yml"),
            str(EXAMPLE / "baseline.jsonl"),
            str(EXAMPLE / "candidate.jsonl"),
        ]
    )
    out, err = capsys.readouterr()
    assert code == 0
    assert out.startswith("# Launch Gate Decision Memo — `summarizer-v2`")
    assert "`p95_latency_budget` | PASS" in out
    assert "`mean_cost_budget` | PASS" in out
    assert "SHIP" in err


def test_writes_markdown_and_json_files(tmp_path: Path, config: Path) -> None:
    b, c = _pair(tmp_path, 0.02)
    md, js = tmp_path / "memo.md", tmp_path / "decision.json"
    code = main(["gate", str(config), str(b), str(c), "--markdown", str(md), "--json", str(js)])
    decision = json.loads(js.read_text(encoding="utf-8"))
    assert code == 0
    assert decision["verdict"] == "SHIP"
    assert decision["release_name"] == "test-release"
    assert decision["bootstrap"]["paired"] is True
    assert {c["name"] for c in decision["checks"]} >= {"statistical_non_regression"}
    assert md.read_text(encoding="utf-8").startswith("# Launch Gate Decision Memo")


def test_json_to_stdout_is_pure_json(
    tmp_path: Path, config: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    b, c = _pair(tmp_path, 0.02)
    assert main(["gate", str(config), str(b), str(c), "--json", "-", "--release", "rc1"]) == 0
    decision = json.loads(capsys.readouterr().out)
    assert decision["release_name"] == "rc1"


def test_regression_fails_with_exit_1(
    tmp_path: Path, config: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    b, c = _pair(tmp_path, -0.10)
    code = main(["gate", str(config), str(b), str(c), "--json", "-"])
    decision = json.loads(capsys.readouterr().out)
    assert code == 1
    assert decision["verdict"] in {"HOLD", "ROLLBACK"}
    failed = [c["name"] for c in decision["checks"] if not c["passed"]]
    assert "statistical_non_regression" in failed


def test_candidate_rows_are_paired_by_sample_id(
    tmp_path: Path, config: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    b, c = _pair(tmp_path, 0.02)
    main(["gate", str(config), str(b), str(c), "--json", "-"])
    ordered = json.loads(capsys.readouterr().out)

    lines = c.read_text(encoding="utf-8").splitlines()
    shuffled = tmp_path / "shuffled.json"  # also exercises the JSON-array format
    shuffled.write_text(json.dumps([json.loads(x) for x in reversed(lines)]), encoding="utf-8")
    main(["gate", str(config), str(b), str(shuffled), "--json", "-"])
    assert json.loads(capsys.readouterr().out)["bootstrap"] == ordered["bootstrap"]


def test_same_length_different_ids_is_an_input_error(tmp_path: Path, config: Path) -> None:
    b = _write_jsonl(tmp_path / "b.jsonl", [{"sample_id": "a", "score": 0.8}])
    c = _write_jsonl(tmp_path / "c.jsonl", [{"sample_id": "z", "score": 0.8}])
    assert main(["gate", str(config), str(b), str(c)]) == 2


def test_different_lengths_run_unpaired(
    tmp_path: Path, config: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    b, c = _pair(tmp_path, 0.02)
    trimmed = _write_jsonl(
        tmp_path / "trimmed.jsonl",
        [json.loads(x) for x in c.read_text(encoding="utf-8").splitlines()[:-5]],
    )
    main(["gate", str(config), str(b), str(trimmed), "--json", "-"])
    assert json.loads(capsys.readouterr().out)["bootstrap"]["paired"] is False


def test_record_defaults_pass_from_threshold_and_veto(tmp_path: Path) -> None:
    path = _write_jsonl(
        tmp_path / "r.jsonl",
        [
            {"sample_id": "a", "overall_score": 0.9, "passed": True, "veto": True},
            {"sample_id": "b", "score": 0.5, "rubric_name": "ignored"},
        ],
    )
    records = load_gate_results(path)
    assert records[0] == GateResultRecord(sample_id="a", score=0.9, passed=True, veto=True)
    assert records[1].passed is None and records[1].veto_triggered is False


def test_vetoed_sample_fails_pass_rate(
    tmp_path: Path, config: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rows = [{"sample_id": f"s{i}", "score": 0.9 - 0.01 * (i % 3)} for i in range(20)]
    b = _write_jsonl(tmp_path / "b.jsonl", rows)
    vetoed = [{**r, "veto": i < 10} for i, r in enumerate(rows)]
    c = _write_jsonl(tmp_path / "c.jsonl", vetoed)
    assert main(["gate", str(config), str(b), str(c), "--json", "-"]) == 1
    decision = json.loads(capsys.readouterr().out)
    assert decision["candidate_pass_rate"] == 0.5
    assert decision["verdict"] == "ROLLBACK"


def test_untrustworthy_calibration_blocks(
    tmp_path: Path, config: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    b, c = _pair(tmp_path, 0.02)
    pairs = tmp_path / "pairs.json"
    pairs.write_text(
        json.dumps(
            [
                {
                    "sample_id": f"p{i}",
                    "human_score": 0.9 if i % 2 else 0.1,
                    "judge_score": 0.9,
                    "judge_confidence": 0.95,
                }
                for i in range(30)
            ]
        ),
        encoding="utf-8",
    )
    code = main(["gate", str(config), str(b), str(c), "--calibration", str(pairs), "--json", "-"])
    decision = json.loads(capsys.readouterr().out)
    assert code == 1
    calib = next(c for c in decision["checks"] if c["name"] == "judge_calibration")
    assert calib["passed"] is False


def test_bad_config_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    b, c = _pair(tmp_path, 0.0)
    bad = tmp_path / "bad.yml"
    bad.write_text("releese: typo\n", encoding="utf-8")
    assert main(["gate", str(bad), str(b), str(c)]) == 2
    assert "releese" in capsys.readouterr().err


@pytest.mark.parametrize(
    "rows",
    [
        [{"sample_id": "a", "score": 1.2}],
        [{"sample_id": "a"}],
        [{"sample_id": "a", "score": 0.5}, {"sample_id": "a", "score": 0.6}],
    ],
)
def test_bad_results_exit_2(
    tmp_path: Path, config: Path, rows: list[dict[str, object]], capsys: pytest.CaptureFixture[str]
) -> None:
    b, _ = _pair(tmp_path, 0.0)
    bad = _write_jsonl(tmp_path / "bad.jsonl", rows)
    assert main(["gate", str(config), str(b), str(bad)]) == 2
    assert "celesta gate:" in capsys.readouterr().err


def test_both_outputs_on_stdout_is_rejected(tmp_path: Path, config: Path) -> None:
    b, c = _pair(tmp_path, 0.0)
    assert main(["gate", str(config), str(b), str(c), "--markdown", "-", "--json", "-"]) == 2


def test_missing_file_exit_2(tmp_path: Path, config: Path) -> None:
    b, _ = _pair(tmp_path, 0.0)
    assert main(["gate", str(config), str(b), str(tmp_path / "nope.jsonl")]) == 2


def test_explain_prints_effective_config_and_checks(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["gate", str(EXAMPLE / "celesta.yml"), "--explain"]) == 0
    out = capsys.readouterr().out
    assert "celesta.yml: valid gate config" in out
    assert "Config" in out and "thresholds" in out and "Gate checks" in out
    # Keys from the file are marked as such; untouched ones show their default.
    assert "summarizer-v2" in out and "file" in out and "default" in out
    assert "min_pass_rate" in out and "0.85" in out
    assert "max_veto_rate" in out and "correct_pass_rate_for_judge" in out
    assert "p95_latency_budget" in out and "`latency_ms`" in out


def test_explain_shows_which_checks_are_off(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = tmp_path / "celesta.yml"
    config.write_text(
        "thresholds:\n  min_power: null\n  require_calibrated_judge: false\n"
        "  require_adequate_sample: true\n",
        encoding="utf-8",
    )
    assert main(["gate", str(config), "--explain"]) == 0
    out = capsys.readouterr().out
    assert "off (min_power is null)" in out
    assert "off (max_p95_latency_ms is null)" in out
    assert "off (max_mean_cost_usd is null)" in out
    assert "judge_calibration" in out and "warning" in out


def test_explain_rejects_an_invalid_config_with_precise_messages(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bad = tmp_path / "bad.yml"
    bad.write_text(
        "releese: typo\nthresholds:\n  min_pass_rat: 0.8\n  max_regression: -0.02\n",
        encoding="utf-8",
    )
    assert main(["gate", str(bad), "--explain"]) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert "is not a valid gate config:" in err
    assert "releese: unknown key (did you mean 'release'?)" in err
    assert "thresholds.min_pass_rat: unknown key (did you mean 'min_pass_rate'?)" in err
    assert "thresholds.max_regression: must be >= 0 (got -0.02)" in err


def test_gate_run_uses_the_same_config_messages(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    b, c = _pair(tmp_path, 0.0)
    bad = tmp_path / "bad.yml"
    bad.write_text("thresholds:\n  min_pass_rate: 1.2\n", encoding="utf-8")
    assert main(["gate", str(bad), str(b), str(c)]) == 2
    assert "thresholds.min_pass_rate: must be <= 1 (got 1.2)" in capsys.readouterr().err


def test_gate_without_result_files_and_without_explain_exits_2(
    config: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["gate", str(config)]) == 2
    assert "BASELINE and CANDIDATE are required" in capsys.readouterr().err
