"""Execution telemetry DAG parsing and structural diagnostics for agent runs."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

__all__ = [
    "LoopFinding",
    "Span",
    "SpanKind",
    "SpanStatus",
    "TraceDiagnostics",
    "TraceGraph",
    "cluster_traces",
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
