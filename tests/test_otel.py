"""Tests for celesta.otel: OpenTelemetry GenAI span import into TraceGraph."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from celesta.otel import load_otel_genai, otel_span_to_span

TRACE_A = "5b8efff798038103d269b633813fc60c"
TRACE_B = "0af7651916cd43dd8448eb211c80319c"
BASE_NS = 1_764_000_000_000_000_000


def _attr(key: str, value: Any) -> dict[str, Any]:
    if isinstance(value, bool):
        return {"key": key, "value": {"boolValue": value}}
    if isinstance(value, int):
        return {"key": key, "value": {"intValue": str(value)}}
    if isinstance(value, float):
        return {"key": key, "value": {"doubleValue": value}}
    if isinstance(value, list):
        values = [{"stringValue": v} for v in value]
        return {"key": key, "value": {"arrayValue": {"values": values}}}
    return {"key": key, "value": {"stringValue": value}}


def _span(
    trace: str,
    span: str,
    parent: str,
    name: str,
    start: int,
    end: int,
    attrs: dict[str, Any],
    status: dict[str, Any] | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "traceId": trace,
        "spanId": span,
        "parentSpanId": parent,
        "name": name,
        "kind": 1,
        "startTimeUnixNano": str(BASE_NS + start * 1_000_000),
        "endTimeUnixNano": str(BASE_NS + end * 1_000_000),
        "attributes": [_attr(k, v) for k, v in attrs.items()],
    }
    if status is not None:
        out["status"] = status
    return out


def _otlp_export() -> dict[str, Any]:
    """Synthetic OTLP/JSON export: a triage agent with a retried tool, plus a failed chat."""
    model = {"gen_ai.operation.name": "chat", "gen_ai.request.model": "example-model-small"}
    tool = {"gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": "search_kb"}
    agent = {"gen_ai.operation.name": "invoke_agent", "gen_ai.agent.name": "ticket_triage"}
    usage1 = {"gen_ai.usage.input_tokens": 812, "gen_ai.usage.output_tokens": 64}
    usage2 = {"gen_ai.usage.input_tokens": 1030, "gen_ai.usage.output_tokens": 148}
    timeout = {"code": 2, "message": "search_kb timed out after 250 ms"}
    spans_a = [
        _span(TRACE_A, "a1", "", "invoke_agent ticket_triage", 0, 1200, agent),
        _span(TRACE_A, "a2", "a1", "chat example-model-small", 50, 400, {**model, **usage1}),
        _span(TRACE_A, "a3", "a1", "execute_tool search_kb", 420, 600, tool),
        _span(
            TRACE_A,
            "a4",
            "a1",
            "execute_tool search_kb",
            620,
            900,
            {**tool, "error.type": "TimeoutError"},
            timeout,
        ),
        _span(TRACE_A, "a5", "a1", "chat example-model-small", 950, 1180, {**model, **usage2}),
    ]
    spans_b = [
        _span(
            TRACE_B,
            "b1",
            "",
            "chat example-model-large",
            0,
            640,
            {"gen_ai.operation.name": "chat", "gen_ai.usage.prompt_tokens": 300},
            {"code": "STATUS_CODE_ERROR", "message": "rate limited"},
        )
    ]
    resource = {"attributes": [_attr("service.name", "ticket-triage-demo")]}
    return {
        "resourceSpans": [
            {"resource": resource, "scopeSpans": [{"spans": spans_a}]},
            {"resource": resource, "scopeSpans": [{"spans": spans_b}]},
        ]
    }


def test_otlp_export_maps_genai_conventions() -> None:
    graphs = load_otel_genai(_otlp_export())
    assert [g.trace_id for g in graphs] == [TRACE_A, TRACE_B]

    graph = graphs[0]
    root = graph.get("a1")
    assert root is not None
    assert (root.kind, root.name, root.parent_id) == ("agent", "ticket_triage", None)
    assert root.duration_ms == pytest.approx(1200.0)

    chat = graph.get("a2")
    assert chat is not None
    assert (chat.kind, chat.name) == ("llm", "example-model-small")
    assert (chat.input_tokens, chat.output_tokens) == (812, 64)
    assert chat.attributes["otel.span_name"] == "chat example-model-small"

    failed = graph.get("a4")
    assert failed is not None
    assert (failed.kind, failed.name, failed.status) == ("tool", "search_kb", "timeout")
    assert failed.error == "search_kb timed out after 250 ms"

    diag = graph.diagnose()
    assert diag.span_count == 5
    assert diag.max_depth == 2
    assert diag.orphaned_span_ids == []
    assert diag.total_input_tokens == 1842
    assert diag.total_output_tokens == 212
    assert diag.critical_path_span_ids[0] == "a1"
    assert "tool:search_kb" in diag.fingerprint


def test_status_codes_legacy_token_keys_and_non_genai_spans() -> None:
    graphs = load_otel_genai(_otlp_export())
    other = graphs[1].get("b1")
    assert other is not None
    assert (other.status, other.error, other.input_tokens) == ("error", "rate limited", 300)
    # No gen_ai.request.model: falls back to the OTel span name.
    assert other.name == "chat example-model-large"

    plain = otel_span_to_span(
        span_id="x", parent_id=None, name="http GET", start_ms=0, end_ms=5, attributes={}
    )
    assert (plain.kind, plain.status, plain.cost_usd) == ("agent", "ok", 0.0)


def test_cost_attribute_is_opt_in() -> None:
    attrs = {"gen_ai.operation.name": "chat", "app.cost_usd": 0.0021}
    kwargs: dict[str, Any] = {
        "span_id": "c",
        "parent_id": None,
        "name": "chat",
        "start_ms": 0.0,
        "end_ms": 1.0,
        "attributes": attrs,
    }
    assert otel_span_to_span(**kwargs).cost_usd == 0.0
    assert otel_span_to_span(**kwargs, cost_attribute="app.cost_usd").cost_usd == 0.0021


def test_loads_json_and_jsonl_files(tmp_path: Path) -> None:
    export = _otlp_export()
    single = tmp_path / "export.json"
    single.write_text(json.dumps(export), encoding="utf-8")
    assert len(load_otel_genai(single)) == 2

    # Collector file exporter: one export request per line.
    lines = tmp_path / "export.jsonl"
    halves = [{"resourceSpans": [rs]} for rs in export["resourceSpans"]]
    lines.write_text("\n".join(json.dumps(h) for h in halves) + "\n", encoding="utf-8")
    graphs = load_otel_genai(str(lines))
    assert [len(g.spans) for g in graphs] == [5, 1]


def test_sdk_span_json() -> None:
    def sdk(span_id: str, parent: str | None, start: str, end: str, **attrs: Any) -> dict[str, Any]:
        return {
            "name": f"span {span_id}",
            "context": {"trace_id": f"0x{TRACE_A}", "span_id": f"0x{span_id}"},
            "parent_id": f"0x{parent}" if parent else None,
            "start_time": start,
            "end_time": end,
            "status": {"status_code": "UNSET"},
            "attributes": attrs,
        }

    spans = [
        sdk("01", None, "2026-01-01T00:00:00.000000Z", "2026-01-01T00:00:01.000000Z"),
        sdk(
            "02",
            "01",
            "2026-01-01T00:00:00.100000Z",
            "2026-01-01T00:00:00.350000Z",
            **{"gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": "lookup_order"},
        ),
    ]
    (graph,) = load_otel_genai(spans)
    assert graph.trace_id == TRACE_A
    child = graph.get("02")
    assert child is not None
    assert (child.parent_id, child.kind, child.name) == ("01", "tool", "lookup_order")
    assert child.duration_ms == pytest.approx(250.0)


def test_rejects_unknown_shapes_and_missing_ids() -> None:
    with pytest.raises(ValueError, match="Unrecognised"):
        load_otel_genai({"spans": []})
    with pytest.raises(ValueError, match="Expected a JSON object"):
        load_otel_genai([[1]])
    bad = _otlp_export()
    bad["resourceSpans"][0]["scopeSpans"][0]["spans"][0]["spanId"] = ""
    with pytest.raises(ValueError, match="missing traceId/spanId"):
        load_otel_genai(bad)
    with pytest.raises(ValueError, match="missing context"):
        load_otel_genai({"context": {}, "name": "x"})


def test_otlp_any_value_decoding() -> None:
    export = _otlp_export()
    root = export["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
    root["attributes"] += [
        _attr("app.flag", True),
        _attr("app.temperature", 0.2),
        _attr("app.tags", ["a", "b"]),
        {"key": "app.meta", "value": {"kvlistValue": {"values": [_attr("k", "v")]}}},
        {"key": "app.blob", "value": {"bytesValue": "AQI="}},
        {"key": "app.empty", "value": {}},
    ]
    span = load_otel_genai(export)[0].get("a1")
    assert span is not None
    attrs = span.attributes
    assert attrs["app.flag"] is True
    assert attrs["app.temperature"] == pytest.approx(0.2)
    assert attrs["app.tags"] == ["a", "b"]
    assert attrs["app.meta"] == {"k": "v"}
    assert attrs["app.blob"] == "AQI="
    assert attrs["app.empty"] is None
    assert attrs["gen_ai.agent.name"] == "ticket_triage"
