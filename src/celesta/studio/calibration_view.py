"""Studio calibration view: kappa, ECE and a reliability diagram from labels."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import BaseModel, Field, ValidationError

from celesta.calibration import CalibrationPair, CalibrationReport, JudgeCalibrator
from celesta.studio.labeling import calibration_pairs
from celesta.studio.store import StudioStore
from celesta.studio.web import get_store, render

__all__ = ["CalibrationSettings", "confusion", "current_pairs", "reliability_points", "router"]

router = APIRouter()

#: Reliability diagram plot area in SVG user units.
PLOT = {"size": 320, "pad": 44}


class CalibrationSettings(BaseModel):
    """Thresholds for one calibration run; defaults match ``JudgeCalibrator``."""

    threshold: float = Field(default=0.75, ge=0.0, le=1.0)
    min_kappa: float = Field(default=0.60, ge=-1.0, le=1.0)
    max_ece: float = Field(default=0.12, ge=0.0, le=1.0)
    max_false_pass: float = Field(default=0.15, ge=0.0, le=1.0)


def current_pairs(store: StudioStore) -> tuple[list[CalibrationPair], str | None]:
    """The calibration set in use: an uploaded pairs file, else the session's labels."""
    if store.uploaded_pairs is not None:
        return store.uploaded_pairs, store.uploaded_pairs_source
    pairs = calibration_pairs(store.samples, store.labels)
    return pairs, ("your labels" if pairs else None)


def confusion(pairs: list[CalibrationPair], threshold: float) -> dict[str, int]:
    """Counts of human/judge pass-fail agreement at ``threshold``."""
    counts = {"both_pass": 0, "false_pass": 0, "false_fail": 0, "both_fail": 0}
    for p in pairs:
        human, judge = p.human_score >= threshold, p.judge_score >= threshold
        key = (
            "both_pass"
            if human and judge
            else "false_pass"
            if judge
            else "false_fail"
            if human
            else "both_fail"
        )
        counts[key] += 1
    return counts


def reliability_points(report: CalibrationReport) -> list[dict[str, Any]]:
    """Non-empty reliability bins mapped into the SVG plot area."""
    size, pad = PLOT["size"], PLOT["pad"]
    largest = max((b.count for b in report.reliability_bins), default=0) or 1
    points = []
    for b in report.reliability_bins:
        if b.count == 0:
            continue
        points.append(
            {
                "bin": b,
                "x": pad + b.avg_confidence * size,
                "y": pad + (1.0 - b.empirical_accuracy) * size,
                "r": 4 + 8 * (b.count / largest) ** 0.5,
            }
        )
    return points


def _page(request: Request, error: str | None = None, status: int = 200) -> HTMLResponse:
    store = get_store(request)
    try:
        settings = CalibrationSettings.model_validate(dict(request.query_params))
    except ValidationError:
        settings = CalibrationSettings()
        error = error or "Some settings were out of range, so the defaults are shown."
    pairs, source = current_pairs(store)
    report = None
    if len(pairs) >= 2:
        report = JudgeCalibrator(
            pass_threshold=settings.threshold,
            min_kappa=settings.min_kappa,
            max_ece=settings.max_ece,
            max_false_pass_rate=settings.max_false_pass,
        ).evaluate(pairs)
    response = render(
        request,
        "calibration.html",
        active="calibration",
        settings=settings,
        pairs=pairs,
        source=source,
        report=report,
        counts=confusion(pairs, settings.threshold),
        points=reliability_points(report) if report else [],
        plot=PLOT,
        error=error,
    )
    response.status_code = status
    return response


@router.get("/calibration", response_class=HTMLResponse)
def calibration(request: Request) -> HTMLResponse:
    return _page(request)


@router.post("/calibration/upload", response_model=None)
async def upload_pairs(request: Request, file: UploadFile) -> Response:
    try:
        raw = json.loads((await file.read()).decode("utf-8"))
        if not isinstance(raw, list) or not raw:
            raise ValueError("expected a non-empty JSON list of calibration pairs")
        pairs = [CalibrationPair.model_validate(item) for item in raw]
    except (ValueError, ValidationError, UnicodeDecodeError) as exc:
        return _page(request, error=f"Could not read {file.filename}: {exc}", status=400)
    store = get_store(request)
    store.uploaded_pairs = pairs
    store.uploaded_pairs_source = file.filename or "upload"
    return RedirectResponse("/calibration", status_code=303)


@router.post("/calibration/use-labels")
def use_labels(request: Request) -> RedirectResponse:
    store = get_store(request)
    store.uploaded_pairs = None
    store.uploaded_pairs_source = None
    return RedirectResponse("/calibration", status_code=303)
