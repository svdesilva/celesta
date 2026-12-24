"""Export the end-to-end example's eval run as `celesta gate` input files.

    python examples/dogfood/export_results.py OUT_DIR

writes ``baseline.jsonl``, ``candidate.jsonl`` and ``calibration.json`` to ``OUT_DIR``. The
dogfood CI workflow gates these with celesta's own GitHub Action, so the action, the CLI and
the example agent are exercised together on every change.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

EXAMPLE_PATH = Path(__file__).resolve().parents[1] / "end_to_end_ship_gate.py"


def _load_example() -> ModuleType:
    spec = importlib.util.spec_from_file_location("end_to_end_ship_gate", EXAMPLE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _rows(results: Sequence[Any], latencies: Sequence[float] = (), costs: Sequence[float] = ()):
    rows: list[dict[str, Any]] = []
    for i, result in enumerate(results):
        row: dict[str, Any] = {
            "sample_id": result.sample_id,
            "score": round(result.overall_score, 6),
            "passed": result.passed,
            "veto": result.veto_triggered,
        }
        if latencies:
            row["latency_ms"] = round(latencies[i], 3)
        if costs:
            row["cost_usd"] = round(costs[i], 6)
        rows.append(row)
    return rows


def export(out_dir: Path) -> dict[str, Path]:
    """Run the example's eval and write the gate input files to ``out_dir``."""
    run = _load_example().build_eval_run()
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "baseline": out_dir / "baseline.jsonl",
        "candidate": out_dir / "candidate.jsonl",
        "calibration": out_dir / "calibration.json",
    }
    baseline = _rows(run.baseline)
    candidate = _rows(run.candidate, run.candidate_latencies_ms, run.candidate_costs_usd)
    for key, rows in (("baseline", baseline), ("candidate", candidate)):
        text = "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows)
        paths[key].write_text(text, encoding="utf-8")
    pairs = [pair.model_dump(mode="json") for pair in run.calibration_pairs]
    paths["calibration"].write_text(json.dumps(pairs, indent=2) + "\n", encoding="utf-8")
    return paths


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out_dir", type=Path, help="Directory to write the result files to.")
    args = parser.parse_args(argv)
    for name, path in export(args.out_dir).items():
        print(f"{name}: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
