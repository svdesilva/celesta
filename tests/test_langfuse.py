"""Tests for celesta.langfuse: Langfuse trace export import into TraceGraph."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from celesta.langfuse import langfuse_observation_to_span, load_langfuse

T0 = "2026-11-20T10:00:00.000Z"


def _ts(ms: int) -> str:
    seconds, millis = divmod(ms, 1000)
    return f"2026-11-20T10:00:{seconds:02d}.{millis:03d}Z"


def _obs(
    obs_id: str,
    obs_type: str,
    name: str | None,
    start: int,
    end: int | None,
    parent: str | None = None,
    trace_id: str = "trace-a",
    **extra: Any,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": obs_id,
        "traceId": trace_id,
        "type": obs_type,
        "name": name,
        "startTime": _ts(start),
        "endTime": _ts(end) if end is not None else None,
        "parentObservationId": parent,
        "level": "DEFAULT",
        "statusMessage": None,
    }
    out.update(extra)
    return out


def _trace_a() -> dict[str, Any]:
    """Synthetic trace: a support agent that retries a KB search three times."""
    observations = [
        _obs("root", "AGENT", "support_agent", 0, 4000),
        _obs(
            "gen-1",
            "GENERATION",
            "plan",
            100,
            1100,
            parent="root",
            model="example-model-small",
            usageDetails={"input": 420, "output": 80, "total": 500},
            costDetails={"input": 0.0021, "output": 0.0008, "total": 0.0029},
        ),
        _obs("tool-1", "TOOL", "search_kb", 1200, 1500, parent="root"),
        _obs("tool-2", "TOOL", "search_kb", 1600, 1900, parent="root"),
        _obs(
            "tool-3",
            "TOOL",
            "search_kb",
            2000,
            3600,
            parent="root",
            level="ERROR",
            statusMessage="upstream timeout after 1.5s",
        ),
        _obs("evt", "EVENT", "user_feedback", 3900, None, parent="root"),
    ]
    return {
        "id": "trace-a",
        "name": "support-run",
        "timestamp": T0,
        "observations": observations,
    }


def _trace_b() -> dict[str, Any]:
    return {
        "id": "trace-b",
        "name": "rag-run",
        "timestamp": T0,
        "observations": [
            _obs("b-root", "SPAN", "pipeline", 0, 900, trace_id="trace-b"),
            _obs("b-ret", "RETRIEVER", "vector_lookup", 10, 200, "b-root", "trace-b"),
            _obs(
                "b-gen",
                "GENERATION",
                None,
                210,
                880,
                "b-root",
                "trace-b",
                model="example-model-large",
                usage={"input": 900, "output": 120, "unit": "TOKENS", "totalCost": 0.004},
                level="ERROR",
                statusMessage="content filter",
            ),
            _obs("b-guard", "GUARDRAIL", "pii_check", 885, 895, "b-root", "trace-b"),
        ],
    }


def test_trace_object_maps_kinds_tokens_cost_and_status() -> None:
    (graph,) = load_langfuse(_trace_a())
    assert graph.trace_id == "trace-a"
    gen = graph.get("gen-1")
    assert gen is not None
    assert gen.kind == "llm"
    assert (gen.input_tokens, gen.output_tokens) == (420, 80)
    assert gen.cost_usd == pytest.approx(0.0029)
    assert gen.duration_ms == pytest.approx(1000.0)
    assert gen.attributes["langfuse.model"] == "example-model-small"

    failed = graph.get("tool-3")
    assert failed is not None
    assert failed.kind == "tool"
    assert failed.status == "timeout"
    assert failed.error == "upstream timeout after 1.5s"

    event = graph.get("evt")
    assert event is not None
    assert event.duration_ms == 0.0


def test_diagnostics_run_on_imported_trace() -> None:
    (graph,) = load_langfuse(_trace_a())
    diag = graph.diagnose()
    assert diag.span_count == 6
    assert diag.critical_path_span_ids[0] == "root"
    assert diag.critical_path_ms == pytest.approx(4000.0)
    assert diag.total_cost_usd == pytest.approx(0.0029)
    assert diag.orphaned_span_ids == []
    assert any(loop.pattern == ("tool:search_kb",) for loop in diag.loops)


def test_legacy_usage_and_model_fallback_name() -> None:
    (graph,) = load_langfuse(_trace_b())
    gen = graph.get("b-gen")
    assert gen is not None
    assert gen.name == "example-model-large"
    assert (gen.input_tokens, gen.output_tokens) == (900, 120)
    assert gen.cost_usd == pytest.approx(0.004)
    assert gen.status == "error"
    assert gen.error == "content filter"
    kinds = {s.span_id: s.kind for s in graph.spans}
    assert kinds["b-ret"] == "retrieval"
    assert kinds["b-guard"] == "guardrail"
    assert kinds["b-root"] == "agent"


def test_paginated_response_and_flat_observations_group_by_trace() -> None:
    flat = _trace_a()["observations"] + _trace_b()["observations"]
    page = {"data": flat, "meta": {"page": 1, "limit": 50, "totalItems": len(flat)}}
    graphs = load_langfuse(page)
    assert [g.trace_id for g in graphs] == ["trace-a", "trace-b"]
    assert [len(g.spans) for g in graphs] == [6, 4]


def test_loads_json_and_jsonl_files(tmp_path: Path) -> None:
    json_path = tmp_path / "traces.json"
    json_path.write_text(json.dumps([_trace_a(), _trace_b()]), encoding="utf-8")
    jsonl_path = tmp_path / "traces.jsonl"
    jsonl_path.write_text(
        "\n".join(json.dumps(t) for t in (_trace_a(), _trace_b())) + "\n", encoding="utf-8"
    )
    for path in (json_path, str(jsonl_path)):
        graphs = load_langfuse(path)
        assert [g.trace_id for g in graphs] == ["trace-a", "trace-b"]


def test_metadata_is_kept_and_payloads_are_not() -> None:
    span = langfuse_observation_to_span(
        _obs(
            "x",
            "GENERATION",
            "answer",
            0,
            10,
            metadata={"tenant": "demo"},
            input={"messages": ["secret prompt"]},
            output="reply",
            costDetails={"input": 0.001, "output": 0.002},
        )
    )
    assert span.attributes["tenant"] == "demo"
    assert span.attributes["langfuse.type"] == "GENERATION"
    assert "input" not in span.attributes
    assert span.cost_usd == pytest.approx(0.003)


def test_cost_falls_back_to_calculated_total_cost() -> None:
    span = langfuse_observation_to_span(
        _obs("x", "GENERATION", "answer", 0, 10, calculatedTotalCost=0.0125)
    )
    assert span.cost_usd == pytest.approx(0.0125)


def test_observation_ids_instead_of_objects_raise_helpful_error() -> None:
    with pytest.raises(ValueError, match="observation ids"):
        load_langfuse({"id": "t1", "observations": ["obs-1", "obs-2"]})


def test_unknown_shape_and_missing_ids_raise() -> None:
    with pytest.raises(ValueError, match="Unrecognised Langfuse JSON"):
        load_langfuse({"foo": "bar"})
    with pytest.raises(ValueError, match="missing 'id'"):
        load_langfuse({"observations": []})
    with pytest.raises(ValueError, match="missing 'id'"):
        langfuse_observation_to_span({"name": "nameless"})
    with pytest.raises(ValueError, match="Expected a JSON object"):
        load_langfuse([42])


def test_empty_trace_yields_empty_graph() -> None:
    (graph,) = load_langfuse({"id": "empty", "observations": []})
    assert graph.diagnose().span_count == 0
