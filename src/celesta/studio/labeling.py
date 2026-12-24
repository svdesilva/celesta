"""Studio labeling: mark judged samples pass/fail to build a calibration set."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import ValidationError

from celesta.calibration import CalibrationPair
from celesta.studio.store import LabelSample
from celesta.studio.web import get_store, render

__all__ = ["SAMPLE_LABELING", "LabelSample", "calibration_pairs", "parse_samples", "router"]

SAMPLE_LABELING = Path(__file__).resolve().parent / "samples" / "labeling.jsonl"

router = APIRouter()


def parse_samples(data: bytes) -> list[LabelSample]:
    """Read samples from a JSON array or JSON Lines; sample ids must be unique."""
    text = data.decode("utf-8").strip()
    if not text:
        raise ValueError("The file is empty.")
    items = (
        json.loads(text)
        if text.startswith("[")
        else [json.loads(line) for line in text.splitlines() if line.strip()]
    )
    samples: list[LabelSample] = []
    for index, item in enumerate(items, start=1):
        try:
            samples.append(LabelSample.model_validate(item))
        except ValidationError as exc:
            raise ValueError(f"record {index} is invalid: {exc}") from exc
    ids = [s.sample_id for s in samples]
    if len(set(ids)) != len(ids):
        raise ValueError("sample_id values must be unique.")
    return samples


def calibration_pairs(samples: list[LabelSample], labels: dict[str, bool]) -> list[CalibrationPair]:
    """Labeled samples as ``CalibrationPair`` objects: pass is 1.0 and fail is 0.0."""
    return [
        CalibrationPair(
            sample_id=s.sample_id,
            human_score=1.0 if labels[s.sample_id] else 0.0,
            judge_score=s.judge_score,
            judge_confidence=s.judge_confidence,
            slice_name=s.slice_name,
        )
        for s in samples
        if s.sample_id in labels
    ]


def _next_unlabeled(samples: list[LabelSample], labels: dict[str, bool]) -> LabelSample | None:
    return next((s for s in samples if s.sample_id not in labels), None)


def _label_page(
    request: Request, sample_id: str | None = None, error: str | None = None, status: int = 200
) -> HTMLResponse:
    store = get_store(request)
    current: LabelSample | None
    if sample_id is not None:
        current = next((s for s in store.samples if s.sample_id == sample_id), None)
        if current is None:
            raise HTTPException(status_code=404, detail=f"No loaded sample {sample_id!r}.")
    else:
        current = _next_unlabeled(store.samples, store.labels)
    position = store.samples.index(current) + 1 if current is not None else None
    response = render(
        request,
        "label.html",
        active="label",
        current=current,
        position=position,
        labeled=[s for s in store.samples if s.sample_id in store.labels],
        error=error,
    )
    response.status_code = status
    return response


@router.get("/label", response_class=HTMLResponse)
def label(request: Request, sample: str | None = None) -> HTMLResponse:
    return _label_page(request, sample_id=sample)


@router.post("/label/upload", response_model=None)
async def upload_samples(request: Request, file: UploadFile) -> Response:
    try:
        samples = parse_samples(await file.read())
    except (ValueError, UnicodeDecodeError) as exc:
        return _label_page(request, error=f"Could not read {file.filename}: {exc}", status=400)
    store = get_store(request)
    store.samples = samples
    store.labels = {}
    store.samples_source = file.filename or "upload"
    return RedirectResponse("/label", status_code=303)


@router.post("/label/sample")
def load_sample_set(request: Request) -> RedirectResponse:
    store = get_store(request)
    store.samples = parse_samples(SAMPLE_LABELING.read_bytes())
    store.labels = {}
    store.samples_source = "sample: support-ticket summaries (synthetic)"
    return RedirectResponse("/label", status_code=303)


@router.post("/label/{sample_id}")
def record_label(
    request: Request, sample_id: str, verdict: Literal["pass", "fail", "clear"] = Form()
) -> RedirectResponse:
    store = get_store(request)
    if not any(s.sample_id == sample_id for s in store.samples):
        raise HTTPException(status_code=404, detail=f"No loaded sample {sample_id!r}.")
    if verdict == "clear":
        store.labels.pop(sample_id, None)
        return RedirectResponse(f"/label?sample={sample_id}", status_code=303)
    store.labels[sample_id] = verdict == "pass"
    return RedirectResponse("/label", status_code=303)


@router.get("/label/export")
def export_labels(request: Request) -> Response:
    store = get_store(request)
    pairs = calibration_pairs(store.samples, store.labels)
    body = json.dumps([p.model_dump(mode="json") for p in pairs], indent=2) + "\n"
    return Response(
        body,
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="calibration_pairs.json"'},
    )
