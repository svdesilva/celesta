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

## Comparing two trace sets

`diff_traces` summarises the runs of a baseline and a candidate (critical-path latency,
cost, tokens, loops, errors and tool calls per trace) and reports the change in each:

```python
from celesta import Span, TraceGraph, diff_traces


def run(trace_id: str, retries: int, llm_ms: float) -> TraceGraph:
    spans = [Span(span_id="root", name="summarize", kind="agent", start_ms=0, end_ms=llm_ms + 200)]
    t = 10.0
    for i in range(retries):
        spans.append(
            Span(span_id=f"r{i}", parent_id="root", name="crm_lookup", kind="tool", start_ms=t, end_ms=t + 40)
        )
        t += 40
    spans.append(
        Span(span_id="llm", parent_id="root", name="draft", kind="llm", start_ms=t, end_ms=t + llm_ms, cost_usd=0.006)
    )
    return TraceGraph(trace_id, spans)


v1 = [run(f"v1-{i}", retries=1, llm_ms=700) for i in range(50)]
v2 = [run(f"v2-{i}", retries=3, llm_ms=500) for i in range(50)]  # faster model, but it retries

diff = diff_traces(v1, v2, baseline_name="v1", candidate_name="v2")
by_name = {m.name: m for m in diff.metrics}
assert by_name["Critical path (mean)"].delta == -200.0  # 900 ms -> 700 ms
assert by_name["Loops per trace"].candidate == 1.0  # three crm_lookup calls in a row
assert diff.tool_calls[0].tool == "crm_lookup" and diff.tool_calls[0].delta_per_trace == 2.0
print(diff.to_markdown())
```

The deltas are differences of set averages (the critical path also gets a p95), so they
describe the change rather than test it. For a confidence interval on a per-trace metric,
pass the per-trace values of both sets to [`bootstrap_compare`](gates.md). From the
command line, `celesta trace v1.jsonl --diff v2.jsonl` prints the same tables and writes
them with `--markdown` and `--json`.

## Reference

::: celesta.traces
    options:
      members_order: source
      show_root_heading: false
