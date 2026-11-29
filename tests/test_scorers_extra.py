"""Additional tests covering built-in rubric scorers and optional adapter guards."""

from __future__ import annotations

import pytest

from celesta.adapters import OpenAIJudgeBackend
from celesta.rubrics import Criterion, EvalSample, Rubric
from celesta.traces import Span, TraceGraph


def test_builtin_json_exact_error_and_latency_scorers() -> None:
    rubric = Rubric(
        name="strict-structured",
        pass_threshold=0.75,
        criteria=[
            Criterion(
                name="exact", weight=0.25, kind="exact_match", params={"expected": '{"ok": true}'}
            ),
            Criterion(
                name="schema", weight=0.25, kind="json_keys", params={"required_keys": ["ok"]}
            ),
            Criterion(name="errors", weight=0.25, kind="no_error_spans"),
            Criterion(name="latency", weight=0.25, kind="latency_budget", params={"max_ms": 200.0}),
        ],
    )
    good_trace = TraceGraph(
        "good", [Span(span_id="1", name="llm", kind="llm", start_ms=0, end_ms=120)]
    )
    good = EvalSample(sample_id="g1", prompt="p", output='{"ok": true}', trace=good_trace)
    good_res = rubric.evaluate_sync(good)
    assert good_res.passed is True
    assert good_res.overall_score == pytest.approx(1.0)

    bad_trace = TraceGraph(
        "bad",
        [Span(span_id="1", name="llm", kind="llm", start_ms=0, end_ms=500, status="error")],
    )
    bad = EvalSample(sample_id="b1", prompt="p", output="not-json", trace=bad_trace)
    bad_res = rubric.evaluate_sync(bad)
    assert bad_res.passed is False
    assert bad_res.overall_score == pytest.approx(0.0)


@pytest.mark.asyncio
async def test_optional_openai_backend_raises_clear_install_hint_when_missing() -> None:
    backend = OpenAIJudgeBackend()
    try:
        import openai  # type: ignore[import-not-found]  # noqa: F401
    except ImportError:
        with pytest.raises(ImportError, match="celesta\\[openai\\]"):
            await backend.grade("sys", "usr")
