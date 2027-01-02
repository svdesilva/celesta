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

## Scores as calibration pairs

If you annotate traces in Langfuse and also run an LLM-as-a-judge eval on them, the two
scores are a calibration set. `load_langfuse_scores` pairs them per trace:

```python
from celesta import JudgeCalibrator
from celesta.langfuse import load_langfuse_scores

pairs = load_langfuse_scores(
    "scores.json",  # GET /api/public/scores page, trace objects with `scores`, or JSON Lines
    human="reviewer-pass",  # ANNOTATION score: the ground truth
    judge="llm-judge",  # EVAL score: the judge under test
    confidence="judge-confidence",  # optional, for ECE
    slice_by="language",  # optional CATEGORICAL score -> slice_name
    value_ranges={"reviewer-pass": (1, 5)},  # rescale scores that are not on [0, 1]
)
report = JudgeCalibrator(pass_threshold=0.5).evaluate(pairs)
```

| Langfuse score | `CalibrationPair` |
| --- | --- |
| `traceId` | `sample_id` (one pair per trace that has both scores) |
| `human` score `value` (`BOOLEAN`: 0 or 1, from `stringValue` if `value` is missing) | `human_score` |
| `judge` score `value` | `judge_score` |
| `confidence` score `value` | `judge_confidence` |
| `slice_by` score `stringValue` (else `value`) | `slice_name` (`"all"` when absent) |

Scores not on `[0, 1]` need their `(min, max)` in `value_ranges`; anything still outside
the range is an error, as is using a `CATEGORICAL` score for anything but `slice_by`. When a
trace was scored twice under the same name, the latest `timestamp` wins. Traces that lack
either score are left out, and an export that yields no pairs raises a `ValueError` naming
the two scores it looked for. Write the pairs out with
`json.dumps([p.model_dump() for p in pairs])` to use them with `celesta calibrate` or
`celesta gate --calibration`.

::: celesta.langfuse
