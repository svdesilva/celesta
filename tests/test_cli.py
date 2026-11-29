"""End-to-end CLI tests for celesta."""

from __future__ import annotations

import json
from pathlib import Path

from celesta.cli import main


def test_cli_trace_policy_and_calibrate(tmp_path: Path) -> None:
    traces = tmp_path / "traces.jsonl"
    traces.write_text(
        json.dumps(
            {
                "trace_id": "t1",
                "span_id": "s1",
                "name": "sql_query",
                "kind": "tool",
                "start_ms": 0,
                "end_ms": 40,
                "cost_usd": 0.004,
            }
        )
        + "\n",
        encoding="utf-8",
    )

    policy = tmp_path / "policy.yaml"
    policy.write_text(
        "name: strict\nrules:\n  - tool: sql_query\n    action: allow\n", encoding="utf-8"
    )

    pairs = tmp_path / "pairs.json"
    data = [
        {
            "sample_id": f"p{i}",
            "human_score": 0.9 if i % 2 == 0 else 0.1,
            "judge_score": 0.92 if i % 2 == 0 else 0.08,
            "judge_confidence": 0.94 if i % 2 == 0 else 0.06,
        }
        for i in range(20)
    ]
    pairs.write_text(json.dumps(data), encoding="utf-8")

    assert main(["trace", str(traces)]) == 0
    assert main(["policy", str(policy), str(traces)]) == 0
    assert main(["calibrate", str(pairs)]) == 0
