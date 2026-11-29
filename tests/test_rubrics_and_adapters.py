"""Tests for celesta.rubrics and celesta.adapters."""

from __future__ import annotations

from pathlib import Path

import pytest

from celesta.adapters import LLMJudgeScorer, MockJudgeBackend, parse_judge_json
from celesta.rubrics import Criterion, EvalSample, JudgeVerdict, Rubric
from celesta.traces import Span, TraceGraph


def test_rubric_weight_validation() -> None:
    with pytest.raises(ValueError, match=r"sum to 1\.0"):
        Rubric(
            name="bad",
            criteria=[
                Criterion(name="a", weight=0.6, kind="exact_match"),
                Criterion(name="b", weight=0.6, kind="exact_match"),
            ],
        )


def test_rubric_veto_overrides_high_weighted_score(tmp_path: Path) -> None:
    rubric = Rubric(
        name="agent-quality",
        pass_threshold=0.70,
        criteria=[
            Criterion(
                name="grounded_facts",
                weight=0.7,
                kind="contains_all",
                params={"terms": ["revenue", "q4"]},
            ),
            Criterion(
                name="no_pii",
                weight=0.3,
                kind="regex",
                veto=True,
                min_score=1.0,
                params={"pattern": r"\b\d{3}-\d{2}-\d{4}\b", "invert": True},
            ),
        ],
    )
    yaml_file = tmp_path / "rubric.yaml"
    rubric.to_yaml(yaml_file)
    reloaded = Rubric.from_yaml(yaml_file)

    sample = EvalSample(
        sample_id="s1",
        prompt="Summarize Q4 revenue.",
        output="Q4 revenue grew 18%. Contact SSN 123-45-6789.",
    )
    result = reloaded.evaluate_sync(sample)

    assert result.overall_score == pytest.approx(0.70)
    assert result.veto_triggered is True
    assert result.passed is False


def test_llm_judge_adapter_with_trace_and_fenced_json() -> None:
    parsed = parse_judge_json(
        '```json\n{"score": 0.92, "confidence": 0.88, "rationale": "Solid"}\n```'
    )
    assert parsed.score == pytest.approx(0.92)
    assert parsed.confidence == pytest.approx(0.88)

    rubric = Rubric(
        name="hybrid",
        pass_threshold=0.75,
        criteria=[
            Criterion(name="reasoning", weight=0.6, kind="llm_judge", description="Accuracy"),
            Criterion(name="no_loops", weight=0.4, kind="no_loops", veto=True, min_score=1.0),
        ],
    )
    scorer = LLMJudgeScorer(
        MockJudgeBackend(
            fn=lambda _s, _u: JudgeVerdict(score=0.9, confidence=0.95, rationale="Clear reasoning")
        )
    )
    trace = TraceGraph("t1", [Span(span_id="1", name="plan", kind="agent", start_ms=0, end_ms=50)])
    sample = EvalSample(sample_id="s2", prompt="Explain", output="Answer", trace=trace)

    res = rubric.evaluate_sync(sample, custom_scorers={"llm_judge": scorer})
    assert res.passed is True
    assert res.overall_score == pytest.approx(0.94)
