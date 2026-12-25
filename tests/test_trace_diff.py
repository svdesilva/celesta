"""Tests for `diff_traces` and `celesta trace --diff`."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from celesta import MetricDelta, Span, TraceDiff, TraceGraph, diff_traces
from celesta.cli import main


def _trace(
    trace_id: str,
    *,
    llm_ms: float = 400.0,
    retries: int = 1,
    cost: float = 0.004,
    error: bool = False,
) -> TraceGraph:
    """A root agent span with one LLM call and ``retries`` consecutive ``lookup`` tool calls."""
    spans = [Span(span_id="root", name="agent", kind="agent", start_ms=0, end_ms=llm_ms + 100)]
    t = 10.0
    for i in range(retries):
        spans.append(
            Span(
                span_id=f"lookup{i}",
                parent_id="root",
                name="lookup",
                kind="tool",
                start_ms=t,
                end_ms=t + 20,
                status="error" if error and i == 0 else "ok",
            )
        )
        t += 20
    spans.append(
        Span(
            span_id="llm",
            parent_id="root",
            name="draft",
            kind="llm",
            start_ms=t,
            end_ms=t + llm_ms,
            input_tokens=500,
            output_tokens=100,
            cost_usd=cost,
        )
    )
    return TraceGraph(trace_id, spans)


def _write_jsonl(path: Path, graphs: list[TraceGraph]) -> Path:
    rows = [{"trace_id": g.trace_id, **s.model_dump(mode="json")} for g in graphs for s in g.spans]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path


def test_diff_reports_latency_cost_loops_and_tool_calls() -> None:
    baseline = [_trace(f"b{i}") for i in range(4)]
    # The candidate retries the lookup three times (a loop), costs more and is slower.
    candidate = [_trace(f"c{i}", llm_ms=600.0, retries=3, cost=0.006) for i in range(2)]

    diff = diff_traces(baseline, candidate, baseline_name="v1", candidate_name="v2")
    by_name = {m.name: m for m in diff.metrics}

    assert (diff.baseline.trace_count, diff.candidate.trace_count) == (4, 2)
    assert (diff.baseline.name, diff.candidate.name) == ("v1", "v2")
    crit = by_name["Critical path (mean)"]
    assert (crit.baseline, crit.candidate) == pytest.approx((500.0, 700.0))
    assert crit.delta == pytest.approx(200.0)
    assert crit.relative == pytest.approx(0.4)
    assert by_name["Cost per trace"].delta == pytest.approx(0.002)
    assert by_name["Tokens per trace"].candidate == 600.0
    assert by_name["Tool calls per trace"].delta == pytest.approx(2.0)
    assert by_name["Loops per trace"].candidate == 1.0
    assert by_name["Traces with loops"].baseline == 0.0
    assert by_name["Traces with loops"].candidate == 1.0

    assert [t.tool for t in diff.tool_calls] == ["lookup"]
    lookup = diff.tool_calls[0]
    assert (lookup.baseline_calls, lookup.candidate_calls) == (4, 6)
    assert (lookup.baseline_per_trace, lookup.candidate_per_trace) == (1.0, 3.0)
    assert lookup.delta_per_trace == 2.0


def test_relative_change_is_none_when_baseline_is_zero() -> None:
    diff = diff_traces([_trace("b")], [_trace("c", error=True)])
    errors = next(m for m in diff.metrics if m.name == "Traces with errors")
    assert (errors.baseline, errors.candidate, errors.delta) == (0.0, 1.0, 1.0)
    assert errors.relative is None


def test_identical_sets_have_zero_deltas() -> None:
    graphs = [_trace("t1"), _trace("t2", retries=2)]
    diff = diff_traces(graphs, graphs)
    assert all(m.delta == 0.0 for m in diff.metrics)
    assert all(t.delta_per_trace == 0.0 for t in diff.tool_calls)


def test_tools_present_on_one_side_only_are_listed() -> None:
    candidate = TraceGraph(
        "c",
        [
            Span(span_id="r", name="agent", kind="agent", start_ms=0, end_ms=50),
            Span(span_id="s", parent_id="r", name="search", kind="tool", start_ms=1, end_ms=9),
        ],
    )
    diff = diff_traces([_trace("b")], [candidate])
    tools = {t.tool: t for t in diff.tool_calls}
    assert set(tools) == {"lookup", "search"}
    assert (tools["lookup"].baseline_calls, tools["lookup"].candidate_calls) == (1, 0)
    assert (tools["search"].baseline_calls, tools["search"].candidate_calls) == (0, 1)


def test_p95_critical_path_tracks_the_slow_tail() -> None:
    fast = [_trace(f"b{i}", llm_ms=100.0) for i in range(9)]
    diff = diff_traces([*fast, _trace("slow", llm_ms=5000.0)], fast)
    mean = next(m for m in diff.metrics if m.name == "Critical path (mean)")
    p95 = next(m for m in diff.metrics if m.name == "Critical path (p95)")
    assert p95.candidate == mean.candidate == 200.0
    assert p95.baseline > mean.baseline > 200.0


def test_empty_side_is_rejected() -> None:
    with pytest.raises(ValueError, match="at least one trace"):
        diff_traces([], [_trace("c")])
    with pytest.raises(ValueError, match="at least one trace"):
        diff_traces([_trace("b")], [])


def test_metric_format_uses_the_unit() -> None:
    def metric(unit: str) -> MetricDelta:
        return MetricDelta(name="m", unit=unit, baseline=0.0, candidate=0.0, delta=0.0)  # type: ignore[arg-type]

    assert metric("ms").format(812.46) == "812.5 ms"
    assert metric("ms").format(-3.0, signed=True) == "-3.0 ms"
    assert metric("usd").format(0.0123) == "$0.0123"
    assert metric("usd").format(0.0123, signed=True) == "+$0.0123"
    assert metric("usd").format(-0.0123, signed=True) == "-$0.0123"
    assert metric("rate").format(0.254, signed=True) == "+25.4%"
    assert metric("count").format(2.5) == "2.50"


def test_markdown_has_both_tables_and_round_trips_through_json() -> None:
    diff = diff_traces([_trace("b")], [_trace("c", retries=3)])
    memo = diff.to_markdown()
    assert memo.startswith("# Trace Diff — `baseline` vs `candidate`")
    assert "## Metrics" in memo and "## Tool calls per trace" in memo
    assert "| Critical path (mean) |" in memo
    assert "| `lookup` | `1.00` (1) | `3.00` (3) | `+2.00` |" in memo
    assert TraceDiff.model_validate_json(diff.model_dump_json()) == diff


def test_cli_diff_prints_tables_and_writes_files(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base = _write_jsonl(tmp_path / "v1.jsonl", [_trace(f"b{i}") for i in range(3)])
    cand = _write_jsonl(tmp_path / "v2.jsonl", [_trace(f"c{i}", retries=3) for i in range(3)])

    assert main(["trace", str(base), "--diff", str(cand)]) == 0
    out = capsys.readouterr().out
    assert "celesta trace diff (v1 -> v2)" in out
    assert "Tool calls per trace" in out and "lookup" in out

    memo = tmp_path / "diff.md"
    decision = tmp_path / "diff.json"
    code = main(
        ["trace", str(base), "--diff", str(cand), "--markdown", str(memo), "--json", str(decision)]
    )
    assert code == 0
    assert capsys.readouterr().out == ""  # files requested, so nothing printed
    assert memo.read_text(encoding="utf-8").startswith("# Trace Diff — `v1` vs `v2`")
    payload = json.loads(decision.read_text(encoding="utf-8"))
    assert payload["candidate"]["trace_count"] == 3
    assert payload["tool_calls"][0]["delta_per_trace"] == 2.0


def test_cli_diff_json_to_stdout(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    base = _write_jsonl(tmp_path / "a.jsonl", [_trace("b")])
    cand = _write_jsonl(tmp_path / "b.jsonl", [_trace("c")])
    assert main(["trace", str(base), "--diff", str(cand), "--json", "-"]) == 0
    assert json.loads(capsys.readouterr().out)["baseline"]["name"] == "a"


def test_cli_diff_rejects_two_stdout_targets_and_missing_files(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base = _write_jsonl(tmp_path / "a.jsonl", [_trace("b")])
    assert main(["trace", str(base), "--diff", str(base), "--markdown", "-", "--json", "-"]) == 2
    assert "cannot both write to stdout" in capsys.readouterr().err
    assert main(["trace", str(base), "--diff", str(tmp_path / "missing.jsonl")]) == 2
    assert "celesta trace:" in capsys.readouterr().err


def test_cli_trace_without_diff_is_unchanged(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base = _write_jsonl(tmp_path / "a.jsonl", [_trace("b")])
    assert main(["trace", str(base)]) == 0
    assert "celesta trace diagnostics (1 trace(s))" in capsys.readouterr().out
