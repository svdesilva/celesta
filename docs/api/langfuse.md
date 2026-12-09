# `celesta.langfuse`

Load a [Langfuse](https://langfuse.com/) trace export into `TraceGraph`, so critical-path,
loop, cost and policy diagnostics run on traces you already record in Langfuse.

```python
from celesta.langfuse import load_langfuse

graphs = load_langfuse("langfuse-trace.json")  # trace JSON, API page, or JSON Lines
for graph in graphs:
    diag = graph.diagnose()
    print(diag.trace_id, f"${diag.total_cost_usd:.4f}", diag.fingerprint)
```

## Accepted input

- A trace object with nested `observations` (`GET /api/public/traces/{traceId}`).
- A paginated `{"data": [...], "meta": {...}}` response from `/api/public/traces` or
  `/api/public/observations`.
- Flat observation objects carrying `traceId`, a JSON array of any of these, or JSON Lines.

The trace list endpoint returns observation **ids** only; `load_langfuse` raises a
`ValueError` pointing you to the per-trace endpoint in that case.

## Field mapping

| Langfuse observation | celesta `Span` |
| --- | --- |
| `id`, `parentObservationId` | `span_id`, `parent_id` |
| `type` = `GENERATION`, `EMBEDDING` | `kind="llm"` (named by `name`, else `model`) |
| `type` = `TOOL` | `kind="tool"` |
| `type` = `RETRIEVER` | `kind="retrieval"` |
| `type` = `GUARDRAIL` | `kind="guardrail"` |
| `type` = `SPAN`, `AGENT`, `CHAIN`, `EVALUATOR`, `EVENT` | `kind="agent"` |
| `usageDetails.input` / `output` (or legacy `usage.input` / `output`) | `input_tokens`, `output_tokens` |
| `costDetails.total` (else sum of `costDetails`, else `calculatedTotalCost`, else `usage.totalCost`) | `cost_usd` |
| `level="ERROR"` | `status="error"` (`"timeout"` when `statusMessage` mentions timeout); message kept in `error` |
| `startTime`, `endTime` | `start_ms`, `end_ms` in epoch milliseconds (no `endTime` means zero duration) |
| `model`, `level`, `modelParameters`, `version`, `metadata` | `attributes` (`langfuse.*` keys plus metadata) |

Prompt and completion payloads (`input`, `output`) are not copied onto spans.

::: celesta.langfuse
