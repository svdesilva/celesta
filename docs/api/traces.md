# `celesta.traces`

Turn the spans of one agent run into a `TraceGraph` and ask structural questions
of it: what was the critical path, where did the cost go, did the agent get stuck
retrying the same call, and which runs share the same execution shape.

## Usage

```python
from celesta import Span, TraceGraph, cluster_traces

spans = [
    Span(span_id="root", name="summarize_ticket", kind="agent", start_ms=0, end_ms=1200),
    Span(
        span_id="kb",
        parent_id="root",
        name="kb_search",
        kind="retrieval",
        start_ms=10,
        end_ms=300,
        cost_usd=0.0004,
    ),
    Span(
        span_id="t1",
        parent_id="root",
        name="crm_lookup",
        kind="tool",
        start_ms=300,
        end_ms=340,
        status="error",
    ),
    Span(
        span_id="t2",
        parent_id="root",
        name="crm_lookup",
        kind="tool",
        start_ms=340,
        end_ms=380,
        status="error",
    ),
    Span(span_id="t3", parent_id="root", name="crm_lookup", kind="tool", start_ms=380, end_ms=420),
    Span(
        span_id="llm",
        parent_id="root",
        name="draft_summary",
        kind="llm",
        start_ms=420,
        end_ms=1150,
        input_tokens=1800,
        output_tokens=220,
        cost_usd=0.0061,
    ),
]
graph = TraceGraph("ticket-001", spans)
diag = graph.diagnose()

assert diag.span_count == 6
assert diag.critical_path_span_ids[0] == "root"
assert diag.error_count == 2
assert diag.loops[0].pattern == ("tool:crm_lookup",)  # three retries in a row
assert diag.loops[0].repetitions == 3
print(f"critical path {diag.critical_path_ms:.0f} ms, cost ${diag.total_cost_usd:.4f}")

# Runs with the same structural fingerprint land in the same cluster.
clusters = cluster_traces([graph, TraceGraph("ticket-002", spans)])
assert len(clusters) == 1
```

To load spans from disk, write one JSON object per line with a `trace_id` field and
call `TraceGraph.from_jsonl(path)`, which returns one graph per trace id.

## Diagnostics at a glance

| Field | Meaning |
|---|---|
| `critical_path_ms` | Longest root-to-leaf path, where a parent counts as at least as long as its slowest child |
| `orphaned_span_ids` | Spans whose `parent_id` is not in the trace |
| `loops` | Runs of at least 3 consecutive identical `kind:name` n-grams (n up to 3) |
| `cost_by_kind` / `latency_by_kind` | Totals grouped by span kind |
| `fingerprint` | `kind:name[status]` tokens joined by `->`, with consecutive repeats collapsed |

## Reference

::: celesta.traces
    options:
      members_order: source
      show_root_heading: false
