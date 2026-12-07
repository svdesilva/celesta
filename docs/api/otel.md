# `celesta.otel`

Load spans recorded with the
[OpenTelemetry GenAI semantic conventions](https://opentelemetry.io/docs/specs/semconv/gen-ai/)
into `TraceGraph`, so critical-path, loop, cost and policy diagnostics run on real
instrumentation instead of hand-built spans.

```python
from celesta.otel import load_otel_genai

graphs = load_otel_genai("otel-export.json")  # OTLP/JSON, JSON Lines, or SDK span JSON
for graph in graphs:
    diag = graph.diagnose()
    print(diag.trace_id, f"{diag.critical_path_ms:.0f} ms", diag.fingerprint)
```

## Attribute mapping

| OpenTelemetry | celesta `Span` |
| --- | --- |
| `traceId` / `context.trace_id` | graph `trace_id` (hex, `0x` prefix stripped) |
| `spanId`, `parentSpanId` | `span_id`, `parent_id` (empty or all-zero parent means root) |
| `gen_ai.operation.name` = `chat`, `text_completion`, `generate_content`, `embeddings` | `kind="llm"`, named by `gen_ai.request.model` |
| `gen_ai.operation.name` = `execute_tool` | `kind="tool"`, named by `gen_ai.tool.name` |
| `gen_ai.operation.name` = `invoke_agent`, `create_agent` | `kind="agent"`, named by `gen_ai.agent.name` |
| `gen_ai.operation.name` = `retrieval` | `kind="retrieval"` |
| any other span | `kind="agent"`, named by the span name |
| `gen_ai.usage.input_tokens` / `output_tokens` (or legacy `prompt_tokens` / `completion_tokens`) | `input_tokens`, `output_tokens` |
| status code `ERROR`, or `error.type` set | `status="error"` (`"timeout"` when `error.type` mentions timeout); status message kept in `error` |
| start / end time | `start_ms`, `end_ms` in epoch milliseconds |
| all attributes | `attributes`, plus `otel.span_name` |

The GenAI conventions define no cost attribute, so `cost_usd` stays `0.0` unless you pass
`cost_attribute="your.cost.attribute"`.

::: celesta.otel
