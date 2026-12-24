"""Studio trace viewer: upload trace exports, then inspect critical path, loops and cost."""

from __future__ import annotations

import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import ValidationError

from celesta.langfuse import load_langfuse
from celesta.otel import load_otel_genai
from celesta.studio.web import get_store, render
from celesta.traces import TraceGraph

__all__ = ["SAMPLE_TRACES", "TRACE_FORMATS", "load_traces", "router", "waterfall_rows"]

SAMPLE_TRACES = Path(__file__).resolve().parent / "samples" / "traces.jsonl"

#: Upload formats: key -> (label, loader taking a file path).
TRACE_FORMATS: dict[str, tuple[str, Callable[[Path], list[TraceGraph]]]] = {
    "celesta": ("celesta span JSONL", TraceGraph.from_jsonl),
    "otel": ("OpenTelemetry GenAI JSON", lambda path: load_otel_genai(path)),
    "langfuse": ("Langfuse export JSON", lambda path: load_langfuse(path)),
}

router = APIRouter()


def load_traces(data: bytes, fmt: str) -> list[TraceGraph]:
    """Parse an uploaded trace export with the library loader for ``fmt``."""
    if fmt not in TRACE_FORMATS:
        raise ValueError(f"Unknown trace format {fmt!r}.")
    loader = TRACE_FORMATS[fmt][1]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "upload"
        path.write_bytes(data)
        graphs = loader(path)
    if not graphs:
        raise ValueError("The file contains no spans.")
    return graphs


def waterfall_rows(graph: TraceGraph) -> list[dict[str, Any]]:
    """Spans in tree order with their depth and bar geometry (percent of the trace)."""
    diag = graph.diagnose()
    spans = graph.spans
    start = min((s.start_ms for s in spans), default=0.0)
    total = max(diag.total_duration_ms, 1e-9)
    critical = set(diag.critical_path_span_ids)
    looped = {sid for loop in diag.loops for sid in loop.span_ids}
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()

    def visit(span_id: str, depth: int) -> None:
        span = graph.get(span_id)
        if span is None or span_id in seen:
            return
        seen.add(span_id)
        rows.append(
            {
                "span": span,
                "depth": depth,
                "left": 100.0 * (span.start_ms - start) / total,
                "width": max(0.4, 100.0 * span.duration_ms / total),
                "critical": span_id in critical,
                "loop": span_id in looped,
            }
        )
        for child in graph.children_of(span_id):
            visit(child.span_id, depth + 1)

    for root in graph.roots():
        visit(root.span_id, 0)
    for span in spans:  # orphans, whose parent is missing from the export
        visit(span.span_id, 0)
    return rows


def _traces_page(request: Request, error: str | None = None, status: int = 200) -> HTMLResponse:
    store = get_store(request)
    summaries = [graph.diagnose() for graph in store.traces]
    response = render(
        request,
        "traces.html",
        active="traces",
        summaries=summaries,
        formats={key: label for key, (label, _) in TRACE_FORMATS.items()},
        error=error,
    )
    response.status_code = status
    return response


@router.get("/traces", response_class=HTMLResponse)
def traces(request: Request) -> HTMLResponse:
    return _traces_page(request)


@router.post("/traces", response_model=None)
async def upload_traces(request: Request, file: UploadFile, fmt: str = Form("celesta")) -> Response:
    try:
        graphs = load_traces(await file.read(), fmt)
    except (ValueError, ValidationError, UnicodeDecodeError) as exc:
        return _traces_page(request, error=f"Could not read {file.filename}: {exc}", status=400)
    store = get_store(request)
    store.traces = graphs
    store.trace_source = file.filename or "upload"
    return RedirectResponse("/traces", status_code=303)


@router.post("/traces/sample")
def load_sample_traces(request: Request) -> RedirectResponse:
    store = get_store(request)
    store.traces = TraceGraph.from_jsonl(SAMPLE_TRACES)
    store.trace_source = "sample: support-ticket summarizer (synthetic)"
    return RedirectResponse("/traces", status_code=303)


@router.get("/traces/{trace_id}", response_class=HTMLResponse)
def trace_detail(request: Request, trace_id: str) -> HTMLResponse:
    graph = next((g for g in get_store(request).traces if g.trace_id == trace_id), None)
    if graph is None:
        raise HTTPException(status_code=404, detail=f"No loaded trace {trace_id!r}.")
    diag = graph.diagnose()
    return render(
        request,
        "trace_detail.html",
        active="traces",
        diag=diag,
        rows=waterfall_rows(graph),
        graph=graph,
    )
