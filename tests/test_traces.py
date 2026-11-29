"""Tests for celesta.traces DAG parsing, critical path, loops, and clustering."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from celesta.traces import Span, TraceGraph, cluster_traces


def test_critical_path_handles_parallel_branches() -> None:
    spans = [
        Span(span_id="root", name="orchestrator", kind="agent", start_ms=0, end_ms=120),
        Span(
            span_id="fast",
            parent_id="root",
            name="cache",
            kind="retrieval",
            start_ms=10,
            end_ms=30,
            cost_usd=0.001,
        ),
        Span(
            span_id="slow",
            parent_id="root",
            name="planner",
            kind="llm",
            start_ms=10,
            end_ms=95,
            input_tokens=400,
            output_tokens=150,
            cost_usd=0.012,
        ),
        Span(
            span_id="leaf",
            parent_id="slow",
            name="sql_query",
            kind="tool",
            start_ms=50,
            end_ms=150,
            cost_usd=0.002,
        ),
    ]
    graph = TraceGraph("tr-parallel", spans)
    diag = graph.diagnose()

    assert diag.span_count == 4
    assert diag.critical_path_ms == pytest.approx(120.0)
    assert diag.critical_path_span_ids == ["root", "slow", "leaf"]
    assert diag.total_input_tokens == 400
    assert diag.total_output_tokens == 150
    assert diag.total_cost_usd == pytest.approx(0.015)
    assert diag.max_depth == 3
    assert diag.orphaned_span_ids == []


def test_loop_detection_catches_retry_and_ping_pong() -> None:
    spans = [
        Span(span_id="s1", name="planner", kind="agent", start_ms=0, end_ms=10),
        Span(span_id="s2", name="sql", kind="tool", start_ms=10, end_ms=20),
        Span(span_id="s3", name="planner", kind="agent", start_ms=20, end_ms=30),
        Span(span_id="s4", name="sql", kind="tool", start_ms=30, end_ms=40),
        Span(span_id="s5", name="planner", kind="agent", start_ms=40, end_ms=50),
        Span(span_id="s6", name="sql", kind="tool", start_ms=50, end_ms=60),
    ]
    graph = TraceGraph("tr-loop", spans)
    loops = graph.detect_loops(min_repeats=3, max_ngram=3)

    assert len(loops) == 1
    assert loops[0].pattern == ("agent:planner", "tool:sql")
    assert loops[0].repetitions == 3
    assert len(loops[0].span_ids) == 6


def test_jsonl_loading_and_clustering(tmp_path: Path) -> None:
    jsonl = tmp_path / "traces.jsonl"
    records = [
        {
            "trace_id": "a",
            "span_id": "1",
            "name": "router",
            "kind": "agent",
            "start_ms": 0,
            "end_ms": 10,
        },
        {
            "trace_id": "a",
            "span_id": "2",
            "parent_id": "1",
            "name": "sql",
            "kind": "tool",
            "start_ms": 10,
            "end_ms": 25,
        },
        {
            "trace_id": "b",
            "span_id": "1",
            "name": "router",
            "kind": "agent",
            "start_ms": 0,
            "end_ms": 12,
        },
        {
            "trace_id": "b",
            "span_id": "2",
            "parent_id": "1",
            "name": "sql",
            "kind": "tool",
            "start_ms": 12,
            "end_ms": 30,
        },
        {
            "trace_id": "c",
            "span_id": "1",
            "name": "router",
            "kind": "agent",
            "start_ms": 0,
            "end_ms": 12,
            "status": "error",
        },
    ]
    jsonl.write_text("\n".join(json.dumps(r) for r in records), encoding="utf-8")

    graphs = TraceGraph.from_jsonl(jsonl)
    clusters = cluster_traces(graphs)

    assert len(graphs) == 3
    assert len(clusters) == 2
    assert len(clusters["agent:router -> tool:sql"]) == 2
    assert len(clusters["agent:router[error]"]) == 1


def test_duplicate_span_id_raises() -> None:
    with pytest.raises(ValueError, match="Duplicate span_id"):
        TraceGraph(
            "bad",
            [
                Span(span_id="dup", name="a"),
                Span(span_id="dup", name="b"),
            ],
        )
