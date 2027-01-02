"""Import Langfuse trace exports into :class:`~celesta.traces.TraceGraph`.

Langfuse stores a run as a *trace* holding a tree of *observations* (spans, generations,
events and the typed agent observations: agent, tool, chain, retriever, embedding, evaluator,
guardrail). This module accepts the JSON shapes you get out of Langfuse without an SDK:

* a **trace object** with nested ``observations``, as returned by
  ``GET /api/public/traces/{traceId}``;
* a **paginated response** ``{"data": [...], "meta": {...}}`` from
  ``GET /api/public/traces`` (with full observations) or ``GET /api/public/observations``;
* **flat observation objects** that carry their own ``traceId``;
* a JSON array of any of the above, or one object per line (JSON Lines).

Observation ``type`` decides the span kind, ``usageDetails`` (or legacy ``usage``) supplies
token counts, ``costDetails`` (or ``calculatedTotalCost``) supplies USD cost, and
``level="ERROR"`` marks a failed span. Model, level, type and metadata are kept on
``Span.attributes``; prompt and completion payloads are not copied.

Langfuse *scores* (a human annotation and an LLM-as-a-judge eval on the same trace, say)
become :class:`~celesta.calibration.CalibrationPair` rows with :func:`load_langfuse_scores`,
from the ``scores`` array of a trace object or the ``GET /api/public/scores`` response.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from celesta.calibration import CalibrationPair
from celesta.traces import Span, SpanKind, SpanStatus, TraceGraph

__all__ = ["langfuse_observation_to_span", "load_langfuse", "load_langfuse_scores"]

_TYPE_KINDS: dict[str, SpanKind] = {
    "GENERATION": "llm",
    "EMBEDDING": "llm",
    "TOOL": "tool",
    "RETRIEVER": "retrieval",
    "GUARDRAIL": "guardrail",
    "AGENT": "agent",
    "CHAIN": "agent",
    "EVALUATOR": "agent",
    "SPAN": "agent",
    "EVENT": "agent",
}

_INPUT_TOKEN_KEYS = ("input", "promptTokens", "prompt_tokens", "input_tokens")
_OUTPUT_TOKEN_KEYS = ("output", "completionTokens", "completion_tokens", "output_tokens")


def _iso_to_ms(raw: Any) -> float | None:
    if raw is None or raw == "":
        return None
    text = str(raw).replace("Z", "+00:00")
    return datetime.fromisoformat(text).timestamp() * 1000.0


def _first_int(source: Any, keys: Sequence[str]) -> int | None:
    if not isinstance(source, Mapping):
        return None
    for key in keys:
        if source.get(key) is not None:
            return int(source[key])
    return None


def _cost(raw: Mapping[str, Any]) -> float:
    details = raw.get("costDetails")
    if isinstance(details, Mapping) and details:
        if details.get("total") is not None:
            return float(details["total"])
        return float(sum(float(v) for v in details.values() if v is not None))
    if raw.get("calculatedTotalCost") is not None:
        return float(raw["calculatedTotalCost"])
    usage = raw.get("usage")
    if isinstance(usage, Mapping) and usage.get("totalCost") is not None:
        return float(usage["totalCost"])
    return 0.0


def _status(raw: Mapping[str, Any]) -> SpanStatus:
    if str(raw.get("level") or "").upper() != "ERROR":
        return "ok"
    return "timeout" if "timeout" in str(raw.get("statusMessage") or "").lower() else "error"


def langfuse_observation_to_span(raw: Mapping[str, Any]) -> Span:
    """Map one Langfuse observation onto a celesta :class:`Span`.

    Args:
        raw: An observation object as it appears in a Langfuse API response or export. Needs
            at least ``id``; ``type``, ``name``, ``startTime``, ``endTime``,
            ``parentObservationId``, ``level``, ``statusMessage``, ``model``,
            ``usageDetails``/``usage``, ``costDetails``/``calculatedTotalCost`` and
            ``metadata`` are used when present.

    Returns:
        The equivalent celesta span. Times are epoch milliseconds; a missing ``endTime`` (for
        example on an ``EVENT``) gives a zero-duration span.

    Raises:
        ValueError: If the observation has no ``id``.
    """
    obs_id = raw.get("id")
    if not obs_id:
        raise ValueError(f"Langfuse observation {raw.get('name')!r} is missing 'id'")
    obs_type = str(raw.get("type") or "SPAN").upper()
    kind: SpanKind = _TYPE_KINDS.get(obs_type, "agent")
    name = raw.get("name") or raw.get("model") or obs_type.lower()

    start = _iso_to_ms(raw.get("startTime"))
    end = _iso_to_ms(raw.get("endTime"))
    start_ms = start if start is not None else 0.0
    end_ms = end if end is not None else start_ms

    usage_details = raw.get("usageDetails")
    usage = raw.get("usage")
    input_tokens = _first_int(usage_details, _INPUT_TOKEN_KEYS)
    if input_tokens is None:
        input_tokens = _first_int(usage, _INPUT_TOKEN_KEYS)
    output_tokens = _first_int(usage_details, _OUTPUT_TOKEN_KEYS)
    if output_tokens is None:
        output_tokens = _first_int(usage, _OUTPUT_TOKEN_KEYS)

    status = _status(raw)
    attributes: dict[str, Any] = {"langfuse.type": obs_type}
    for key in ("level", "model", "modelParameters", "completionStartTime", "version"):
        if raw.get(key) is not None:
            attributes[f"langfuse.{key}"] = raw[key]
    metadata = raw.get("metadata")
    if isinstance(metadata, Mapping):
        attributes.update({str(k): v for k, v in metadata.items()})

    parent = raw.get("parentObservationId")
    return Span(
        span_id=str(obs_id),
        parent_id=str(parent) if parent else None,
        name=str(name),
        kind=kind,
        status=status,
        start_ms=start_ms,
        end_ms=end_ms,
        input_tokens=input_tokens or 0,
        output_tokens=output_tokens or 0,
        cost_usd=_cost(raw),
        attributes=attributes,
        error=(raw.get("statusMessage") or "error") if status != "ok" else None,
    )


def _documents(source: str | Path | Mapping[str, Any] | Sequence[Any]) -> list[Any]:
    if isinstance(source, Mapping):
        return [source]
    if isinstance(source, str | Path):
        text = Path(source).read_text(encoding="utf-8")
        try:
            return [json.loads(text)]
        except json.JSONDecodeError:
            return [json.loads(line) for line in text.splitlines() if line.strip()]
    return list(source)


def _items(docs: Iterable[Any]) -> Iterable[Mapping[str, Any]]:
    for doc in docs:
        if isinstance(doc, list):
            yield from _items(doc)
        elif isinstance(doc, Mapping) and isinstance(doc.get("data"), list):
            yield from _items(doc["data"])
        elif isinstance(doc, Mapping):
            yield doc
        else:
            raise ValueError(f"Expected a JSON object, got {type(doc).__name__}")


def load_langfuse(source: str | Path | Mapping[str, Any] | Sequence[Any]) -> list[TraceGraph]:
    """Load a Langfuse export and group its observations into one :class:`TraceGraph` per trace.

    Args:
        source: A path to a JSON or JSON Lines export, an already-parsed trace object or
            paginated ``{"data": [...]}`` response, or a sequence of parsed trace or
            observation objects.

    Returns:
        One graph per Langfuse trace id, in order of first appearance. A trace with no
        observations yields an empty graph.

    Raises:
        ValueError: If a trace lists observation ids instead of observation objects (fetch
            each trace with ``GET /api/public/traces/{traceId}`` for full observations), if an
            observation has no ``id`` or ``traceId``, or if an object has an unknown shape.

    Example:
        ```python
        from celesta.langfuse import load_langfuse

        for graph in load_langfuse("langfuse-trace.json"):
            diag = graph.diagnose()
            print(diag.trace_id, diag.total_cost_usd, diag.fingerprint)
        ```
    """
    grouped: dict[str, list[Span]] = {}
    for item in _items(_documents(source)):
        if "observations" in item:
            trace_id = str(item.get("id") or "")
            if not trace_id:
                raise ValueError("Langfuse trace object is missing 'id'")
            spans = grouped.setdefault(trace_id, [])
            for obs in item.get("observations") or []:
                if not isinstance(obs, Mapping):
                    raise ValueError(
                        f"Trace {trace_id!r} lists observation ids, not objects; export it "
                        "with GET /api/public/traces/{traceId} to include full observations"
                    )
                spans.append(langfuse_observation_to_span(obs))
        elif "traceId" in item and ("type" in item or "startTime" in item):
            trace_id = str(item.get("traceId") or "")
            if not trace_id:
                raise ValueError(f"Langfuse observation {item.get('id')!r} has no 'traceId'")
            grouped.setdefault(trace_id, []).append(langfuse_observation_to_span(item))
        else:
            raise ValueError(
                "Unrecognised Langfuse JSON: expected a trace with 'observations' or an "
                "observation with 'traceId'"
            )
    return [TraceGraph(trace_id=tid, spans=spans) for tid, spans in grouped.items()]


def _is_score(item: Mapping[str, Any]) -> bool:
    return "name" in item and ("value" in item or "stringValue" in item)


def _score_items(docs: Iterable[Any]) -> Iterable[Mapping[str, Any]]:
    """Yield score objects from trace objects (their ``scores`` array) or flat score lists."""
    for item in _items(docs):
        if isinstance(item.get("scores"), list):
            trace_id = item.get("id")
            for score in item["scores"]:
                if not isinstance(score, Mapping):
                    raise ValueError(
                        f"Trace {trace_id!r} lists score ids, not objects; export it with "
                        "GET /api/public/traces/{traceId} or GET /api/public/scores"
                    )
                yield score if score.get("traceId") else {**score, "traceId": trace_id}
        elif _is_score(item):
            yield item
        else:
            raise ValueError(
                "Unrecognised Langfuse JSON: expected a trace with 'scores' or a score object "
                "with 'name' and 'value'"
            )


def _score_value(score: Mapping[str, Any], value_range: tuple[float, float] | None) -> float:
    raw = score.get("value")
    if raw is None:
        text = str(score.get("stringValue") or "").strip().lower()
        if text in {"true", "false"}:
            raw = 1.0 if text == "true" else 0.0
        else:
            raise ValueError(
                f"Langfuse score {score.get('name')!r} on trace {score.get('traceId')!r} has no "
                "numeric value (categorical scores can only be used for slice_by)"
            )
    value = float(raw)
    if value_range is not None:
        lo, hi = value_range
        value = (value - lo) / (hi - lo)
    if not (0.0 <= value <= 1.0):
        raise ValueError(
            f"Langfuse score {score.get('name')!r} on trace {score.get('traceId')!r} is {raw}, "
            "outside [0, 1]; give its (min, max) in value_ranges to rescale it"
        )
    return value


def load_langfuse_scores(
    source: str | Path | Mapping[str, Any] | Sequence[Any],
    *,
    human: str,
    judge: str,
    confidence: str | None = None,
    slice_by: str | None = None,
    value_ranges: Mapping[str, tuple[float, float]] | None = None,
) -> list[CalibrationPair]:
    """Pair a human score with a judge score per trace, as calibration pairs.

    Args:
        source: A path to a JSON or JSON Lines export, or parsed data: trace objects with a
            ``scores`` array (``GET /api/public/traces/{traceId}``), a paginated
            ``{"data": [...]}`` response from ``GET /api/public/scores``, a list of score
            objects, or a mix.
        human: Name of the score holding the human (ground-truth) label, typically an
            ``ANNOTATION`` score.
        judge: Name of the automated judge's score, typically an ``EVAL`` score.
        confidence: Optional name of a score holding the judge's confidence in ``[0, 1]``.
        slice_by: Optional name of a (usually ``CATEGORICAL``) score whose ``stringValue``
            (else ``value``) names the trace's slice; traces without it fall in ``"all"``.
        value_ranges: ``(min, max)`` per score name for scores not already on ``[0, 1]``,
            such as a 1-to-5 human rating; values are rescaled linearly.

    Returns:
        One pair per trace that carries both the ``human`` and the ``judge`` score, keyed by
        trace id, in order of first appearance. ``BOOLEAN`` scores map to 0 and 1. When a
        trace has several scores with the same name, the latest ``timestamp`` wins.

    Raises:
        ValueError: If no trace carries both scores, a score value is outside ``[0, 1]`` after
            rescaling, a needed score is categorical, or an object has an unknown shape.

    Example:
        ```python
        from celesta import JudgeCalibrator
        from celesta.langfuse import load_langfuse_scores

        pairs = load_langfuse_scores(
            "scores.json", human="reviewer-pass", judge="llm-judge", slice_by="language"
        )
        print(JudgeCalibrator(pass_threshold=0.5).evaluate(pairs).is_trustworthy)
        ```
    """
    wanted = (
        {human, judge}
        | ({confidence} if confidence else set())
        | ({slice_by} if slice_by else set())
    )
    ranges = dict(value_ranges or {})
    for name, (lo, hi) in ranges.items():
        if hi <= lo:
            raise ValueError(f"value_ranges[{name!r}] must be (min, max) with max > min")
    # trace id -> score name -> (timestamp, score)
    latest: dict[str, dict[str, tuple[str, Mapping[str, Any]]]] = {}
    for score in _score_items(_documents(source)):
        name = str(score.get("name"))
        if name not in wanted:
            continue
        trace_id = str(score.get("traceId") or "")
        if not trace_id:
            raise ValueError(f"Langfuse score {name!r} has no 'traceId'")
        stamp = str(score.get("timestamp") or "")
        by_name = latest.setdefault(trace_id, {})
        if name not in by_name or stamp >= by_name[name][0]:
            by_name[name] = (stamp, score)

    pairs: list[CalibrationPair] = []
    for trace_id, by_name in latest.items():
        if human not in by_name or judge not in by_name:
            continue
        slice_name = "all"
        if slice_by and slice_by in by_name:
            tag = by_name[slice_by][1]
            slice_name = str(tag.get("stringValue") or tag.get("value") or "all")
        conf: float | None = None
        if confidence and confidence in by_name:
            conf = _score_value(by_name[confidence][1], ranges.get(confidence))
        pairs.append(
            CalibrationPair(
                sample_id=trace_id,
                human_score=_score_value(by_name[human][1], ranges.get(human)),
                judge_score=_score_value(by_name[judge][1], ranges.get(judge)),
                judge_confidence=conf,
                slice_name=slice_name,
            )
        )
    if not pairs:
        raise ValueError(
            f"No Langfuse trace carries both the {human!r} and the {judge!r} score; check the "
            "score names (and that the export includes scores)"
        )
    return pairs
