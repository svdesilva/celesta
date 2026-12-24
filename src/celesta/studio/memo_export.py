"""Studio memo export: run the gate on two result files and download the decision memo."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import yaml
from fastapi import APIRouter, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import ValidationError

from celesta.cli import parse_gate_results, run_gate
from celesta.gates import GateConfig
from celesta.studio.calibration_view import current_pairs
from celesta.studio.web import get_store, render

__all__ = ["SAMPLE_GATE_DIR", "memo_filename", "parse_config", "router"]

SAMPLE_GATE_DIR = Path(__file__).resolve().parent / "samples" / "gate"

router = APIRouter()


def parse_config(text: str) -> GateConfig:
    """Validate gate-config YAML (or JSON) text; empty text gives the defaults."""
    raw: Any = yaml.safe_load(text) if text.strip() else None
    return GateConfig.model_validate({} if raw is None else raw)


def memo_filename(release: str, suffix: str) -> str:
    """A safe download name such as ``memo-summarizer-v2.md``."""
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", release).strip("-.") or "release"
    return f"memo-{slug}.{suffix}"


def _page(request: Request, error: str | None = None, status: int = 200) -> HTMLResponse:
    store = get_store(request)
    pairs, pairs_source = current_pairs(store)
    response = render(
        request,
        "memo.html",
        active="memo",
        decision=store.decision,
        memo=store.decision.to_markdown() if store.decision else None,
        pairs=pairs,
        pairs_source=pairs_source,
        error=error,
    )
    response.status_code = status
    return response


async def _text(upload: UploadFile | None) -> str:
    if upload is None or not upload.filename:
        return ""
    return (await upload.read()).decode("utf-8")


@router.get("/memo", response_class=HTMLResponse)
def memo(request: Request) -> HTMLResponse:
    return _page(request)


@router.post("/memo", response_model=None)
async def decide(
    request: Request,
    baseline: UploadFile,
    candidate: UploadFile,
    config: UploadFile | None = None,
    release: str = Form(""),
    use_calibration: bool = Form(False),
) -> Response:
    store = get_store(request)
    try:
        gate_config = parse_config(await _text(config))
        pairs = current_pairs(store)[0] if use_calibration else None
        decision = run_gate(
            gate_config,
            parse_gate_results(await _text(baseline), baseline.filename or "baseline"),
            parse_gate_results(await _text(candidate), candidate.filename or "candidate"),
            calibration_pairs=pairs or None,
            release=release.strip() or None,
        )
    except (ValueError, ValidationError, UnicodeDecodeError, yaml.YAMLError) as exc:
        return _page(request, error=f"Could not run the gate: {exc}", status=400)
    store.decision = decision
    return RedirectResponse("/memo", status_code=303)


@router.post("/memo/sample")
def decide_sample(request: Request, use_calibration: bool = Form(False)) -> RedirectResponse:
    store = get_store(request)
    pairs = current_pairs(store)[0] if use_calibration else None
    store.decision = run_gate(
        parse_config((SAMPLE_GATE_DIR / "celesta.yml").read_text(encoding="utf-8")),
        parse_gate_results((SAMPLE_GATE_DIR / "baseline.jsonl").read_text(encoding="utf-8")),
        parse_gate_results((SAMPLE_GATE_DIR / "candidate.jsonl").read_text(encoding="utf-8")),
        calibration_pairs=pairs or None,
    )
    return RedirectResponse("/memo", status_code=303)


@router.get("/memo/download.{fmt}")
def download(request: Request, fmt: str) -> Response:
    decision = get_store(request).decision
    if decision is None:
        raise HTTPException(status_code=404, detail="Run the gate first.")
    if fmt == "md":
        body, media = decision.to_markdown(), "text/markdown; charset=utf-8"
    elif fmt == "json":
        body = json.dumps(decision.model_dump(mode="json"), indent=2) + "\n"
        media = "application/json"
    else:
        raise HTTPException(status_code=404, detail="Use .md or .json.")
    name = memo_filename(decision.release_name, fmt)
    return Response(
        body, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'}
    )
