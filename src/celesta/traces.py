"""Execution telemetry DAG parsing and structural diagnostics for agent runs."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path
from statistics import fmean
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, Field

__all__ = [
    "LoopFinding",
    "MetricDelta",
    "Span",
    "SpanKind",
    "SpanStatus",
    "ToolCallDelta",
    "TraceDiagnostics",
    "TraceDiff",
    "TraceGraph",
    "TraceSetSummary",
    "cluster_traces",
    "diff_traces",
]

SpanKind = Literal["agent", "llm", "tool", "retrieval", "guardrail", "handoff"]
SpanStatus = Literal["ok", "error", "blocked", "timeout"]


class Span(BaseModel):
    """A single execution unit inside an agent trace."""

    span_id: str
    parent_id: str | None = None
    name: str
    kind: SpanKind = "agent"
    status: SpanStatus = "ok"
    start_ms: float = 0.0
    end_ms: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    attributes: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None

    @property
    def duration_ms(self) -> float:
        """Wall-clock span duration in milliseconds."""
        return max(0.0, self.end_ms - self.start_ms)

    @property
    def total_tokens(self) -> int:
        """Total prompt and completion tokens recorded on this span."""
        return max(0, self.input_tokens) + max(0, self.output_tokens)


class LoopFinding(BaseModel):
    """A detected repetitive call cycle or ping-pong loop within a trace."""

    pattern: tuple[str, ...]
    repetitions: int
    span_ids: list[str]


class TraceDiagnostics(BaseModel):
    """Summary diagnostics extracted from an execution DAG."""

    trace_id: str
    span_count: int
    total_duration_ms: float
    critical_path_ms: float
    critical_path_span_ids: list[str]
    total_input_tokens: int
    total_output_tokens: int
    total_cost_usd: float
    error_count: int
    blocked_count: int
    max_depth: int
    orphaned_span_ids: list[str]
    loops: list[LoopFinding]
    cost_by_kind: dict[str, float]
    latency_by_kind: dict[str, float]
    fingerprint: str


class TraceGraph:
    """Directed acyclic graph representation of an agent run."""

    def __init__(self, trace_id: str, spans: Sequence[Span]) -> None:
        self.trace_id = trace_id
        self._spans: dict[str, Span] = {}
        self._ordered: list[Span] = sorted(spans, key=lambda s: (s.start_ms, s.end_ms, s.span_id))
        self._children: dict[str, list[Span]] = defaultdict(list)
        self._orphans: list[str] = []

        for span in self._ordered:
            if span.span_id in self._spans:
                raise ValueError(f"Duplicate span_id detected: {span.span_id!r}")
            self._spans[span.span_id] = span

        for span in self._ordered:
            if span.parent_id is None:
                continue
            if span.parent_id in self._spans and span.parent_id != span.span_id:
                self._children[span.parent_id].append(span)
            else:
                self._orphans.append(span.span_id)

    @property
    def spans(self) -> list[Span]:
        """All spans ordered chronologically by start time."""
        return list(self._ordered)

    def get(self, span_id: str) -> Span | None:
        """Look up a span by identifier."""
        return self._spans.get(span_id)

    def roots(self) -> list[Span]:
        """Return top-level root spans (excluding orphans whose parents are missing)."""
        return [s for s in self._ordered if s.parent_id is None]

    def children_of(self, span_id: str) -> list[Span]:
        """Return direct child spans ordered chronologically."""
        return list(self._children.get(span_id, []))

    def critical_path(self) -> tuple[float, list[str]]:
        """Compute the longest-duration root-to-leaf execution path in milliseconds."""
        if not self._ordered:
            return 0.0, []

        memo: dict[str, tuple[float, list[str]]] = {}
        visiting: set[str] = set()

        def dfs(span: Span) -> tuple[float, list[str]]:
            if span.span_id in memo:
                return memo[span.span_id]
            if span.span_id in visiting:
                return span.duration_ms, [span.span_id]

            visiting.add(span.span_id)
            children = self._children.get(span.span_id, [])
            if not children:
                res = (span.duration_ms, [span.span_id])
            else:
                best_child_dur = -1.0
                best_child_path: list[str] = []
                for child in children:
                    child_dur, child_path = dfs(child)
                    if child_dur > best_child_dur:
                        best_child_dur = child_dur
                        best_child_path = child_path
                # Parent span work may wrap children; take max(parent, parent-overhead + child)
                total_dur = max(span.duration_ms, best_child_dur)
                res = (total_dur, [span.span_id, *best_child_path])
            visiting.remove(span.span_id)
            memo[span.span_id] = res
            return res

        candidates = self.roots() or [self._spans[sid] for sid in self._orphans] or self._ordered
        best_dur = -1.0
        best_path: list[str] = []
        for root in candidates:
            dur, path = dfs(root)
            if dur > best_dur:
                best_dur = dur
                best_path = path
        return max(0.0, best_dur), best_path

    def max_depth(self) -> int:
        """Maximum nesting depth across the trace DAG."""
        if not self._ordered:
            return 0

        visiting: set[str] = set()

        def depth(span: Span) -> int:
            if span.span_id in visiting:
                return 1
            visiting.add(span.span_id)
            children = self._children.get(span.span_id, [])
            d = 1 if not children else 1 + max(depth(c) for c in children)
            visiting.remove(span.span_id)
            return d

        roots = self.roots() or self._ordered
        return max(depth(r) for r in roots)

    def detect_loops(self, min_repeats: int = 3, max_ngram: int = 3) -> list[LoopFinding]:
        """Detect consecutive repeated n-gram execution patterns (retry/ping-pong loops)."""
        if min_repeats < 2:
            raise ValueError("min_repeats must be >= 2")
        if max_ngram < 1:
            raise ValueError("max_ngram must be >= 1")

        tokens = [f"{s.kind}:{s.name}" for s in self._ordered]
        n = len(tokens)
        findings: list[LoopFinding] = []
        covered: set[int] = set()

        for width in range(1, max_ngram + 1):
            idx = 0
            while idx + width * min_repeats <= n:
                if any(pos in covered for pos in range(idx, idx + width)):
                    idx += 1
                    continue
                pattern = tuple(tokens[idx : idx + width])
                reps = 1
                cursor = idx + width
                while cursor + width <= n and tuple(tokens[cursor : cursor + width]) == pattern:
                    reps += 1
                    cursor += width
                if reps >= min_repeats:
                    span_ids = [s.span_id for s in self._ordered[idx:cursor]]
                    findings.append(
                        LoopFinding(pattern=pattern, repetitions=reps, span_ids=span_ids)
                    )
                    covered.update(range(idx, cursor))
                    idx = cursor
                else:
                    idx += 1

        return findings

    def fingerprint(self) -> str:
        """Generate a compact structural execution signature for clustering."""
        parts: list[str] = []
        prev: str | None = None
        for span in self._ordered:
            suffix = f"[{span.status}]" if span.status != "ok" else ""
            token = f"{span.kind}:{span.name}{suffix}"
            if token != prev:
                parts.append(token)
                prev = token
        return " -> ".join(parts)

    def diagnose(self) -> TraceDiagnostics:
        """Run full structural, latency, cost, and loop diagnostics on this trace."""
        if not self._ordered:
            return TraceDiagnostics(
                trace_id=self.trace_id,
                span_count=0,
                total_duration_ms=0.0,
                critical_path_ms=0.0,
                critical_path_span_ids=[],
                total_input_tokens=0,
                total_output_tokens=0,
                total_cost_usd=0.0,
                error_count=0,
                blocked_count=0,
                max_depth=0,
                orphaned_span_ids=[],
                loops=[],
                cost_by_kind={},
                latency_by_kind={},
                fingerprint="",
            )

        min_start = min(s.start_ms for s in self._ordered)
        max_end = max(s.end_ms for s in self._ordered)
        crit_ms, crit_path = self.critical_path()

        cost_by_kind: dict[str, float] = defaultdict(float)
        latency_by_kind: dict[str, float] = defaultdict(float)
        for span in self._ordered:
            cost_by_kind[span.kind] += span.cost_usd
            latency_by_kind[span.kind] += span.duration_ms

        return TraceDiagnostics(
            trace_id=self.trace_id,
            span_count=len(self._ordered),
            total_duration_ms=max(0.0, max_end - min_start),
            critical_path_ms=crit_ms,
            critical_path_span_ids=crit_path,
            total_input_tokens=sum(max(0, s.input_tokens) for s in self._ordered),
            total_output_tokens=sum(max(0, s.output_tokens) for s in self._ordered),
            total_cost_usd=round(sum(s.cost_usd for s in self._ordered), 6),
            error_count=sum(1 for s in self._ordered if s.status == "error"),
            blocked_count=sum(1 for s in self._ordered if s.status == "blocked"),
            max_depth=self.max_depth(),
            orphaned_span_ids=list(self._orphans),
            loops=self.detect_loops(),
            cost_by_kind=dict(cost_by_kind),
            latency_by_kind=dict(latency_by_kind),
            fingerprint=self.fingerprint(),
        )

    @classmethod
    def from_dicts(cls, trace_id: str, records: Sequence[dict[str, Any]]) -> TraceGraph:
        """Build a TraceGraph from raw dictionaries."""
        spans = [Span.model_validate(item) for item in records]
        return cls(trace_id=trace_id, spans=spans)

    @classmethod
    def from_jsonl(cls, path: str | Path) -> list[TraceGraph]:
        """Load one or more TraceGraphs grouped by trace_id from a JSONL file."""
        grouped: dict[str, list[Span]] = defaultdict(list)
        file_path = Path(path)
        for line_no, raw in enumerate(file_path.read_text(encoding="utf-8").splitlines(), start=1):
            stripped = raw.strip()
            if not stripped:
                continue
            payload = json.loads(stripped)
            if not isinstance(payload, dict):
                raise ValueError(f"Expected JSON object on line {line_no}")
            trace_id = str(payload.get("trace_id") or payload.get("run_id") or "default")
            span = Span.model_validate(payload)
            grouped[trace_id].append(span)
        return [cls(trace_id=tid, spans=spans) for tid, spans in grouped.items()]


def cluster_traces(graphs: Sequence[TraceGraph]) -> dict[str, list[TraceGraph]]:
    """Group TraceGraphs by structural execution fingerprint."""
    clusters: dict[str, list[TraceGraph]] = defaultdict(list)
    for graph in graphs:
        clusters[graph.fingerprint()].append(graph)
    return dict(clusters)


class TraceSetSummary(BaseModel):
    """Aggregate diagnostics over a set of traces, one side of a `TraceDiff`."""

    name: str
    trace_count: int
    mean_spans: float
    mean_critical_path_ms: float
    p95_critical_path_ms: float
    mean_cost_usd: float
    total_cost_usd: float
    mean_tokens: float
    error_trace_rate: float
    loop_trace_rate: float
    mean_loops: float
    mean_tool_calls: float
    tool_calls: dict[str, int]


class MetricDelta(BaseModel):
    """Candidate-minus-baseline change in one aggregate trace metric."""

    name: str
    unit: Literal["count", "ms", "usd", "rate"]
    baseline: float
    candidate: float
    delta: float
    relative: float | None = None

    def format(self, value: float, *, signed: bool = False) -> str:
        """Format ``value`` in this metric's unit (``+`` sign for deltas when ``signed``)."""
        sign = "+" if signed else ""
        if self.unit == "ms":
            return f"{value:{sign}.1f} ms"
        if self.unit == "usd":
            text = f"{value:{sign}.4f}"
            return f"{text[0]}${text[1:]}" if text[0] in "+-" else f"${text}"
        if self.unit == "rate":
            return f"{value:{sign}.1%}"
        return f"{value:{sign}.2f}"


class ToolCallDelta(BaseModel):
    """Change in how often one tool is called per trace."""

    tool: str
    baseline_calls: int
    candidate_calls: int
    baseline_per_trace: float
    candidate_per_trace: float
    delta_per_trace: float


class TraceDiff(BaseModel):
    """Descriptive comparison of two trace sets: latency, cost, loops and tool usage.

    The deltas are differences of set averages, not hypothesis tests. For a confidence
    interval on a per-trace metric, feed the per-trace values to
    ``celesta.gates.bootstrap_compare``.
    """

    baseline: TraceSetSummary
    candidate: TraceSetSummary
    metrics: list[MetricDelta]
    tool_calls: list[ToolCallDelta]

    def to_markdown(self) -> str:
        """Render the diff as a Markdown report with a metric table and a tool-call table."""
        lines = [
            f"# Trace Diff — `{self.baseline.name}` vs `{self.candidate.name}`",
            "",
            f"{self.baseline.trace_count} baseline trace(s), "
            f"{self.candidate.trace_count} candidate trace(s).",
            "",
            "## Metrics",
            "",
            "| Metric | Baseline | Candidate | Delta | Change |",
            "|---|---:|---:|---:|---:|",
        ]
        for m in self.metrics:
            change = "n/a" if m.relative is None else f"{m.relative:+.1%}"
            lines.append(
                f"| {m.name} | `{m.format(m.baseline)}` | `{m.format(m.candidate)}` | "
                f"`{m.format(m.delta, signed=True)}` | {change} |"
            )
        if self.tool_calls:
            lines += [
                "",
                "## Tool calls per trace",
                "",
                "| Tool | Baseline | Candidate | Delta |",
                "|---|---:|---:|---:|",
            ]
            for t in self.tool_calls:
                lines.append(
                    f"| `{t.tool}` | `{t.baseline_per_trace:.2f}` ({t.baseline_calls}) | "
                    f"`{t.candidate_per_trace:.2f}` ({t.candidate_calls}) | "
                    f"`{t.delta_per_trace:+.2f}` |"
                )
        return "\n".join(lines) + "\n"


def _summarize(name: str, graphs: Sequence[TraceGraph]) -> TraceSetSummary:
    diags = [g.diagnose() for g in graphs]
    tool_calls: dict[str, int] = defaultdict(int)
    for g in graphs:
        for span in g.spans:
            if span.kind == "tool":
                tool_calls[span.name] += 1
    crit = [d.critical_path_ms for d in diags]
    return TraceSetSummary(
        name=name,
        trace_count=len(diags),
        mean_spans=round(fmean(d.span_count for d in diags), 6),
        mean_critical_path_ms=round(fmean(crit), 6),
        p95_critical_path_ms=round(float(np.percentile(crit, 95)), 6),
        mean_cost_usd=round(fmean(d.total_cost_usd for d in diags), 6),
        total_cost_usd=round(sum(d.total_cost_usd for d in diags), 6),
        mean_tokens=round(fmean(d.total_input_tokens + d.total_output_tokens for d in diags), 6),
        error_trace_rate=round(fmean(1.0 if d.error_count else 0.0 for d in diags), 6),
        loop_trace_rate=round(fmean(1.0 if d.loops else 0.0 for d in diags), 6),
        mean_loops=round(fmean(len(d.loops) for d in diags), 6),
        mean_tool_calls=round(sum(tool_calls.values()) / len(diags), 6),
        tool_calls=dict(sorted(tool_calls.items())),
    )


def diff_traces(
    baseline: Sequence[TraceGraph],
    candidate: Sequence[TraceGraph],
    *,
    baseline_name: str = "baseline",
    candidate_name: str = "candidate",
) -> TraceDiff:
    """Compare two trace sets on critical-path latency, cost, tokens, errors, loops and tools.

    Each metric is averaged over the traces of a set (p95 for the critical path), and the
    delta is ``candidate - baseline``. ``relative`` is the delta as a share of the baseline
    value, or ``None`` when the baseline is zero. Tool calls are counted per ``tool`` span
    name and reported per trace, so sets of different sizes compare like for like.
    """
    if not baseline or not candidate:
        raise ValueError("Both baseline and candidate must contain at least one trace.")
    base = _summarize(baseline_name, baseline)
    cand = _summarize(candidate_name, candidate)

    fields: list[tuple[str, str, Literal["count", "ms", "usd", "rate"]]] = [
        ("Spans per trace", "mean_spans", "count"),
        ("Critical path (mean)", "mean_critical_path_ms", "ms"),
        ("Critical path (p95)", "p95_critical_path_ms", "ms"),
        ("Cost per trace", "mean_cost_usd", "usd"),
        ("Tokens per trace", "mean_tokens", "count"),
        ("Tool calls per trace", "mean_tool_calls", "count"),
        ("Loops per trace", "mean_loops", "count"),
        ("Traces with loops", "loop_trace_rate", "rate"),
        ("Traces with errors", "error_trace_rate", "rate"),
    ]
    metrics: list[MetricDelta] = []
    for label, attr, unit in fields:
        b = float(getattr(base, attr))
        c = float(getattr(cand, attr))
        metrics.append(
            MetricDelta(
                name=label,
                unit=unit,
                baseline=b,
                candidate=c,
                delta=round(c - b, 6),
                relative=round((c - b) / b, 6) if b != 0.0 else None,
            )
        )

    tools: list[ToolCallDelta] = []
    for tool in sorted(set(base.tool_calls) | set(cand.tool_calls)):
        b_calls = base.tool_calls.get(tool, 0)
        c_calls = cand.tool_calls.get(tool, 0)
        b_rate = b_calls / base.trace_count
        c_rate = c_calls / cand.trace_count
        tools.append(
            ToolCallDelta(
                tool=tool,
                baseline_calls=b_calls,
                candidate_calls=c_calls,
                baseline_per_trace=round(b_rate, 6),
                candidate_per_trace=round(c_rate, 6),
                delta_per_trace=round(c_rate - b_rate, 6),
            )
        )
    return TraceDiff(baseline=base, candidate=cand, metrics=metrics, tool_calls=tools)
