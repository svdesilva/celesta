"""Wall-clock benchmark of trace analysis on large (10k-span) synthetic traces.

Run ``python benchmarks/trace_bench.py`` to time ``TraceGraph`` construction and each
diagnostic on three 10,000-span trace shapes, and to probe the deepest single-chain trace that
``TraceGraph.diagnose()`` handles. It prints a Markdown table; ``--json PATH`` also writes the
numbers to a file.

Timings depend on the machine, so they are not part of ``results.json`` or its CI drift
check. The traces are generated deterministically, so the span counts, depths and loop counts
are the same on every run.
"""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from celesta import __version__
from celesta.traces import Span, SpanKind, TraceGraph

DEFAULT_SPANS = 10_000
DEFAULT_REPEATS = 5
SHAPES = ("agent_loop", "wide", "tree")


def agent_loop_trace(n_spans: int = DEFAULT_SPANS, seed: int = 7) -> list[Span]:
    """A realistic agent run: one root, then repeated turns of ``agent -> llm, tool...``.

    Each turn is an ``agent`` step with an ``llm`` call and one to three ``tool`` or
    ``retrieval`` calls under it, so the trace is shallow (depth 3) and long, with token
    counts, costs and the occasional error, as in a long-running production agent.
    """
    rng = np.random.default_rng(seed)
    tools = ("search", "fetch_ticket", "update_ticket", "lookup_customer")
    spans = [Span(span_id="root", name="support_agent", kind="agent", start_ms=0.0, end_ms=0.0)]
    clock = 0.0
    turn = 0
    while len(spans) < n_spans:
        turn_id = f"turn-{turn}"
        turn_start = clock
        children: list[Span] = []
        llm_ms = float(rng.uniform(200, 1200))
        children.append(
            Span(
                span_id=f"{turn_id}-llm",
                parent_id=turn_id,
                name="plan",
                kind="llm",
                start_ms=clock,
                end_ms=clock + llm_ms,
                input_tokens=int(rng.integers(500, 4000)),
                output_tokens=int(rng.integers(50, 600)),
                cost_usd=round(float(rng.uniform(0.001, 0.02)), 6),
            )
        )
        clock += llm_ms
        for call in range(int(rng.integers(1, 4))):
            kind: SpanKind = "retrieval" if rng.random() < 0.25 else "tool"
            call_ms = float(rng.uniform(20, 400))
            children.append(
                Span(
                    span_id=f"{turn_id}-call-{call}",
                    parent_id=turn_id,
                    name=str(rng.choice(tools)),
                    kind=kind,
                    status="error" if rng.random() < 0.02 else "ok",
                    start_ms=clock,
                    end_ms=clock + call_ms,
                )
            )
            clock += call_ms
        spans.append(
            Span(
                span_id=turn_id,
                parent_id="root",
                name="step",
                kind="agent",
                start_ms=turn_start,
                end_ms=clock,
            )
        )
        spans.extend(children)
        turn += 1
    spans = spans[:n_spans]
    kept = {s.span_id for s in spans}
    # Truncation can cut a turn's last children but never keeps a child without its turn.
    assert all(s.parent_id is None or s.parent_id in kept for s in spans)
    spans[0] = spans[0].model_copy(update={"end_ms": clock})
    return spans


def wide_trace(n_spans: int = DEFAULT_SPANS) -> list[Span]:
    """One root with ``n_spans - 1`` direct children: a maximal fan-out (depth 2)."""
    spans = [Span(span_id="root", name="orchestrator", start_ms=0.0, end_ms=float(n_spans))]
    spans.extend(
        Span(
            span_id=f"c{i}",
            parent_id="root",
            name=f"tool_{i % 50}",
            kind="tool",
            start_ms=float(i),
            end_ms=float(i) + 1.0 + (i % 7),
        )
        for i in range(1, n_spans)
    )
    return spans


def tree_trace(n_spans: int = DEFAULT_SPANS, branching: int = 4) -> list[Span]:
    """A complete ``branching``-ary tree filled breadth-first (depth 8 for 10k spans)."""
    spans: list[Span] = []
    for i in range(n_spans):
        parent = None if i == 0 else f"n{(i - 1) // branching}"
        spans.append(
            Span(
                span_id=f"n{i}",
                parent_id=parent,
                name=f"sub_agent_{i % branching}",
                start_ms=float(i),
                end_ms=float(i) + 5.0 + (i % 11),
            )
        )
    return spans


def chain_trace(depth: int) -> list[Span]:
    """A single parent-to-child chain ``depth`` spans deep (e.g. nested sub-agent hand-offs)."""
    return [
        Span(
            span_id=f"s{i}",
            parent_id=f"s{i - 1}" if i else None,
            name="handoff",
            kind="handoff",
            start_ms=float(i),
            end_ms=float(2 * depth - i),
        )
        for i in range(depth)
    ]


def build_shape(shape: str, n_spans: int = DEFAULT_SPANS) -> list[Span]:
    """Generate the named trace shape with ``n_spans`` spans."""
    if shape == "agent_loop":
        return agent_loop_trace(n_spans)
    if shape == "wide":
        return wide_trace(n_spans)
    if shape == "tree":
        return tree_trace(n_spans)
    raise ValueError(f"Unknown trace shape: {shape!r}")


def _median_ms(fn: Callable[[], object], repeats: int) -> float:
    times: list[float] = []
    for _ in range(repeats):
        start = time.perf_counter()
        fn()
        times.append((time.perf_counter() - start) * 1000.0)
    return statistics.median(times)


def bench_shape(spans: Sequence[Span], repeats: int = DEFAULT_REPEATS) -> dict[str, Any]:
    """Time construction and each diagnostic on one trace; median milliseconds per operation."""
    graph = TraceGraph("bench", spans)
    diag = graph.diagnose()
    timings = {
        "build_graph": _median_ms(lambda: TraceGraph("bench", spans), repeats),
        "critical_path": _median_ms(graph.critical_path, repeats),
        "max_depth": _median_ms(graph.max_depth, repeats),
        "detect_loops": _median_ms(graph.detect_loops, repeats),
        "fingerprint": _median_ms(graph.fingerprint, repeats),
        "diagnose": _median_ms(graph.diagnose, repeats),
    }
    return {
        "spans": diag.span_count,
        "max_depth": diag.max_depth,
        "loops": len(diag.loops),
        "timings_ms": {name: round(ms, 3) for name, ms in timings.items()},
    }


def max_diagnosable_chain_depth(upper: int = DEFAULT_SPANS) -> int:
    """Deepest single-chain trace (up to ``upper``) that ``diagnose()`` completes on.

    ``critical_path`` and ``max_depth`` recurse once (or twice) per nesting level, so very deep
    traces hit Python's recursion limit before they hit any performance limit.
    """

    def ok(depth: int) -> bool:
        try:
            TraceGraph("chain", chain_trace(depth)).diagnose()
        except RecursionError:
            return False
        return True

    if ok(upper):
        return upper
    lo, hi = 1, upper
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if ok(mid):
            lo = mid
        else:
            hi = mid - 1
    return lo


def run(n_spans: int = DEFAULT_SPANS, repeats: int = DEFAULT_REPEATS) -> dict[str, Any]:
    """Benchmark every shape and probe the chain-depth limit."""
    return {
        "environment": {
            "celesta": __version__,
            "python": platform.python_version(),
            "platform": f"{platform.system()} {platform.machine()}",
            "recursion_limit": sys.getrecursionlimit(),
        },
        "n_spans": n_spans,
        "repeats": repeats,
        "shapes": {shape: bench_shape(build_shape(shape, n_spans), repeats) for shape in SHAPES},
        "max_chain_depth": max_diagnosable_chain_depth(n_spans),
    }


def to_markdown(results: dict[str, Any]) -> str:
    """Render benchmark results as a Markdown table (median ms per operation)."""
    ops = ("build_graph", "critical_path", "max_depth", "detect_loops", "fingerprint", "diagnose")
    header = "| Shape | Spans | Depth | Loops | " + " | ".join(f"`{op}`" for op in ops) + " |"
    lines = [header, "|---|---:|---:|---:|" + "---:|" * len(ops)]
    for shape, res in results["shapes"].items():
        cells = " | ".join(f"{res['timings_ms'][op]:.1f}" for op in ops)
        lines.append(
            f"| `{shape}` | {res['spans']:,} | {res['max_depth']} | {res['loops']} | {cells} |"
        )
    env = results["environment"]
    lines += [
        "",
        f"Median of {results['repeats']} runs, in milliseconds. celesta {env['celesta']}, "
        f"Python {env['python']}, {env['platform']}.",
        f"Deepest single-chain trace `diagnose()` completes on: {results['max_chain_depth']:,} "
        f"spans (recursion limit {env['recursion_limit']}).",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--spans", type=int, default=DEFAULT_SPANS, help="spans per trace")
    parser.add_argument("--repeats", type=int, default=DEFAULT_REPEATS, help="runs per timing")
    parser.add_argument("--json", type=Path, default=None, help="also write results to PATH")
    args = parser.parse_args(argv)
    if args.spans < 2 or args.repeats < 1:
        parser.error("--spans must be >= 2 and --repeats >= 1")

    results = run(args.spans, args.repeats)
    print(to_markdown(results))
    if args.json is not None:
        args.json.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
