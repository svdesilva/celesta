"""Tests for the 10k-span trace analysis benchmark (`benchmarks/trace_bench.py`)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

from celesta.traces import TraceGraph

ROOT = Path(__file__).resolve().parent.parent
BENCH_PATH = ROOT / "benchmarks" / "trace_bench.py"


@pytest.fixture(scope="module")
def bench() -> ModuleType:
    spec = importlib.util.spec_from_file_location("trace_bench", BENCH_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(("shape", "depth"), [("agent_loop", 3), ("wide", 2), ("tree", 8)])
def test_shapes_have_exact_size_one_root_and_expected_depth(
    bench: ModuleType, shape: str, depth: int
) -> None:
    graph = TraceGraph("t", bench.build_shape(shape, 10_000))
    diag = graph.diagnose()
    assert diag.span_count == 10_000
    assert len(graph.roots()) == 1
    assert diag.orphaned_span_ids == []
    assert diag.max_depth == depth


def test_agent_loop_is_deterministic_and_realistic(bench: ModuleType) -> None:
    first = bench.agent_loop_trace(500)
    assert first == bench.agent_loop_trace(500)
    kinds = {s.kind for s in first}
    assert {"agent", "llm", "tool"} <= kinds
    assert any(s.status == "error" for s in bench.agent_loop_trace(2_000))
    diag = TraceGraph("t", first).diagnose()
    assert diag.total_cost_usd > 0
    assert diag.total_input_tokens > 0


def test_unknown_shape_is_rejected(bench: ModuleType) -> None:
    with pytest.raises(ValueError, match="Unknown trace shape"):
        bench.build_shape("spiral", 10)


def test_chain_depth_probe_finds_the_recursion_limit(bench: ModuleType) -> None:
    limit = bench.max_diagnosable_chain_depth(2_000)
    assert 1 <= limit < 2_000
    TraceGraph("ok", bench.chain_trace(limit)).diagnose()
    # The probe runs a few stack frames deeper than this call, so allow a small margin.
    with pytest.raises(RecursionError):
        TraceGraph("too-deep", bench.chain_trace(limit + 20)).diagnose()
    assert bench.max_diagnosable_chain_depth(50) == 50


def test_run_reports_every_operation_and_renders_markdown(bench: ModuleType) -> None:
    results = bench.run(n_spans=300, repeats=1)
    assert set(results["shapes"]) == set(bench.SHAPES)
    for res in results["shapes"].values():
        assert res["spans"] == 300
        assert set(res["timings_ms"]) == {
            "build_graph",
            "critical_path",
            "max_depth",
            "detect_loops",
            "fingerprint",
            "diagnose",
        }
        assert all(ms >= 0 for ms in res["timings_ms"].values())
    table = bench.to_markdown(results)
    assert "| `agent_loop` | 300 |" in table
    assert "Deepest single-chain trace" in table


def test_main_writes_json(
    bench: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "trace_bench.json"
    assert bench.main(["--spans", "200", "--repeats", "1", "--json", str(out)]) == 0
    assert "| Shape |" in capsys.readouterr().out
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["n_spans"] == 200
    assert data["shapes"]["wide"]["max_depth"] == 2


def test_main_rejects_bad_arguments(bench: ModuleType) -> None:
    with pytest.raises(SystemExit):
        bench.main(["--spans", "1"])
