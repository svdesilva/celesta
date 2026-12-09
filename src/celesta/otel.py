"""Import OpenTelemetry GenAI semantic-convention spans into :class:`~celesta.traces.TraceGraph`.

Two JSON shapes are accepted:

* **OTLP/JSON** (``{"resourceSpans": [...]}``), as written by the OpenTelemetry Collector
  ``file`` exporter or the OTLP/HTTP JSON encoding. A file may hold one export object, or one
  export object per line (JSON Lines).
* **SDK span JSON**, as produced by ``ReadableSpan.to_json()`` in the Python SDK (and the
  ``ConsoleSpanExporter``): a single span object, a JSON array of them, or one per line.

Spans are mapped with the `GenAI semantic conventions
<https://opentelemetry.io/docs/specs/semconv/gen-ai/>`_: ``gen_ai.operation.name`` decides the
span kind, ``gen_ai.usage.*`` supplies token counts, and the tool, agent or model name gives the
span a stable name for loop detection and fingerprinting. Every source attribute is kept on
``Span.attributes``.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from celesta.traces import Span, SpanKind, SpanStatus, TraceGraph

__all__ = ["load_otel_genai", "otel_span_to_span"]

_OPERATION_KINDS: dict[str, SpanKind] = {
    "chat": "llm",
    "text_completion": "llm",
    "generate_content": "llm",
    "embeddings": "llm",
    "execute_tool": "tool",
    "invoke_agent": "agent",
    "create_agent": "agent",
    "retrieval": "retrieval",
}

_NAME_KEYS: dict[SpanKind, tuple[str, ...]] = {
    "tool": ("gen_ai.tool.name",),
    "agent": ("gen_ai.agent.name",),
    "llm": ("gen_ai.request.model", "gen_ai.response.model"),
}

_INPUT_TOKEN_KEYS = ("gen_ai.usage.input_tokens", "gen_ai.usage.prompt_tokens")
_OUTPUT_TOKEN_KEYS = ("gen_ai.usage.output_tokens", "gen_ai.usage.completion_tokens")


def _any_value(value: Mapping[str, Any]) -> Any:
    """Decode an OTLP/JSON ``AnyValue`` into a plain Python value."""
    if "stringValue" in value:
        return value["stringValue"]
    if "boolValue" in value:
        return bool(value["boolValue"])
    if "intValue" in value:
        return int(value["intValue"])  # int64 is encoded as a JSON string
    if "doubleValue" in value:
        return float(value["doubleValue"])
    if "arrayValue" in value:
        return [_any_value(v) for v in value["arrayValue"].get("values", [])]
    if "kvlistValue" in value:
        return _otlp_attributes(value["kvlistValue"].get("values", []))
    if "bytesValue" in value:
        return value["bytesValue"]
    return None


def _otlp_attributes(items: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    return {str(item["key"]): _any_value(item.get("value", {})) for item in items}


def _hex_id(raw: Any) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip().lower().removeprefix("0x")
    if not text or set(text) == {"0"}:
        return None
    return text


def _iso_to_ms(raw: Any) -> float:
    if raw is None:
        return 0.0
    text = str(raw).replace("Z", "+00:00")
    return datetime.fromisoformat(text).timestamp() * 1000.0


def _first_int(attrs: Mapping[str, Any], keys: Sequence[str]) -> int:
    for key in keys:
        if attrs.get(key) is not None:
            return int(attrs[key])
    return 0


def _status(code: Any, attrs: Mapping[str, Any]) -> SpanStatus:
    error_type = str(attrs.get("error.type", "")).lower()
    is_error = str(code).upper() in {"2", "ERROR", "STATUS_CODE_ERROR"} or bool(error_type)
    if not is_error:
        return "ok"
    return "timeout" if "timeout" in error_type else "error"


def otel_span_to_span(
    *,
    span_id: str,
    parent_id: str | None,
    name: str,
    start_ms: float,
    end_ms: float,
    attributes: Mapping[str, Any],
    status_code: Any = None,
    status_message: str | None = None,
    cost_attribute: str | None = None,
) -> Span:
    """Map one decoded OpenTelemetry span onto a celesta :class:`Span`.

    Args:
        span_id: Hex span identifier.
        parent_id: Hex parent span identifier, or ``None`` for a root span.
        name: The OpenTelemetry span name, used when no GenAI name attribute is present.
        start_ms: Start time in milliseconds since the Unix epoch.
        end_ms: End time in milliseconds since the Unix epoch.
        attributes: Flat span attributes.
        status_code: OTLP status code (``2``, ``"STATUS_CODE_ERROR"`` or ``"ERROR"`` mean error).
        status_message: Status description, kept as ``Span.error`` on failed spans.
        cost_attribute: Optional attribute holding a per-span USD cost. The GenAI conventions
            define no cost attribute, so cost is ``0.0`` unless you name one.

    Returns:
        The equivalent celesta span.
    """
    attrs = dict(attributes)
    operation = str(attrs.get("gen_ai.operation.name", "")).lower()
    kind: SpanKind = _OPERATION_KINDS.get(operation, "agent")
    display = name
    for key in _NAME_KEYS.get(kind, ()):
        if attrs.get(key):
            display = str(attrs[key])
            break
    status = _status(status_code, attrs)
    error = None
    if status != "ok":
        error = status_message or (str(attrs["error.type"]) if attrs.get("error.type") else None)
    cost = float(attrs.get(cost_attribute, 0.0) or 0.0) if cost_attribute else 0.0
    return Span(
        span_id=span_id,
        parent_id=parent_id,
        name=display,
        kind=kind,
        status=status,
        start_ms=start_ms,
        end_ms=end_ms,
        input_tokens=_first_int(attrs, _INPUT_TOKEN_KEYS),
        output_tokens=_first_int(attrs, _OUTPUT_TOKEN_KEYS),
        cost_usd=cost,
        attributes={"otel.span_name": name, **attrs},
        error=error,
    )


def _from_otlp(
    payload: Mapping[str, Any], cost_attribute: str | None
) -> Iterable[tuple[str, Span]]:
    for resource_spans in payload.get("resourceSpans", []):
        for scope_spans in resource_spans.get("scopeSpans", []):
            for raw in scope_spans.get("spans", []):
                span_id = _hex_id(raw.get("spanId"))
                trace_id = _hex_id(raw.get("traceId"))
                if span_id is None or trace_id is None:
                    raise ValueError(f"OTLP span {raw.get('name')!r} is missing traceId/spanId")
                status = raw.get("status") or {}
                yield (
                    trace_id,
                    otel_span_to_span(
                        span_id=span_id,
                        parent_id=_hex_id(raw.get("parentSpanId")),
                        name=str(raw.get("name", "")),
                        start_ms=int(raw.get("startTimeUnixNano", 0)) / 1e6,
                        end_ms=int(raw.get("endTimeUnixNano", 0)) / 1e6,
                        attributes=_otlp_attributes(raw.get("attributes", [])),
                        status_code=status.get("code"),
                        status_message=status.get("message"),
                        cost_attribute=cost_attribute,
                    ),
                )


def _from_sdk(raw: Mapping[str, Any], cost_attribute: str | None) -> tuple[str, Span]:
    context = raw.get("context") or {}
    span_id = _hex_id(context.get("span_id"))
    trace_id = _hex_id(context.get("trace_id"))
    if span_id is None or trace_id is None:
        raise ValueError(f"SDK span {raw.get('name')!r} is missing context.trace_id/span_id")
    status = raw.get("status") or {}
    return trace_id, otel_span_to_span(
        span_id=span_id,
        parent_id=_hex_id(raw.get("parent_id")),
        name=str(raw.get("name", "")),
        start_ms=_iso_to_ms(raw.get("start_time")),
        end_ms=_iso_to_ms(raw.get("end_time")),
        attributes=raw.get("attributes") or {},
        status_code=status.get("status_code"),
        status_message=status.get("description"),
        cost_attribute=cost_attribute,
    )


def _documents(source: str | Path | Mapping[str, Any] | Sequence[Any]) -> list[Any]:
    if isinstance(source, Mapping):
        return [source]
    if isinstance(source, str | Path):
        text = Path(source).read_text(encoding="utf-8")
        try:
            return [json.loads(text)]
        except json.JSONDecodeError:
            return [json.loads(line) for line in text.splitlines() if line.strip()]
    return list(source)


def load_otel_genai(
    source: str | Path | Mapping[str, Any] | Sequence[Any],
    *,
    cost_attribute: str | None = None,
) -> list[TraceGraph]:
    """Load OpenTelemetry GenAI spans and group them into one :class:`TraceGraph` per trace.

    Args:
        source: A path to a JSON or JSON Lines export, an already-parsed OTLP/JSON export
            object, or a sequence of parsed export objects / SDK span objects.
        cost_attribute: Optional span attribute holding a USD cost (see
            :func:`otel_span_to_span`).

    Returns:
        One graph per ``traceId``, in order of first appearance. Times are epoch milliseconds.

    Raises:
        ValueError: If a span has no trace or span id, or a document has an unknown shape.

    Example:
        ```python
        from celesta.otel import load_otel_genai

        for graph in load_otel_genai("otel-export.json"):
            diag = graph.diagnose()
            print(diag.trace_id, diag.critical_path_ms, diag.total_input_tokens)
        ```
    """
    grouped: dict[str, list[Span]] = defaultdict(list)
    for doc in _documents(source):
        items = doc if isinstance(doc, list) else [doc]
        for item in items:
            if not isinstance(item, Mapping):
                raise ValueError(f"Expected a JSON object, got {type(item).__name__}")
            if "resourceSpans" in item:
                for trace_id, span in _from_otlp(item, cost_attribute):
                    grouped[trace_id].append(span)
            elif "context" in item:
                trace_id, span = _from_sdk(item, cost_attribute)
                grouped[trace_id].append(span)
            else:
                raise ValueError(
                    "Unrecognised OpenTelemetry JSON: expected 'resourceSpans' (OTLP) "
                    "or 'context' (SDK span)"
                )
    return [TraceGraph(trace_id=tid, spans=spans) for tid, spans in grouped.items()]
