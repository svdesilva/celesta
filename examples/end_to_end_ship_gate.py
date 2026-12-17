"""End-to-end celesta workflow: traces -> policy -> rubric -> calibration -> ship gate."""

from __future__ import annotations

import zlib
from collections.abc import Callable
from typing import NamedTuple

import numpy as np

from celesta import (
    BudgetPolicy,
    CalibrationPair,
    Criterion,
    EvalResult,
    EvalSample,
    GateDecision,
    GateThresholds,
    JudgeCalibrator,
    JudgeVerdict,
    LLMJudgeScorer,
    MockJudgeBackend,
    ModelCandidate,
    PolicyEngine,
    PolicyReport,
    PolicySet,
    PromotionGate,
    Rubric,
    Span,
    SPRTTest,
    ToolRule,
    TraceGraph,
    pareto_frontier,
)


def _sample_trace(trace_id: str, latency_ms: float, cost_usd: float) -> TraceGraph:
    return TraceGraph(
        trace_id=trace_id,
        spans=[
            Span(
                span_id="root",
                name="support_agent",
                kind="agent",
                start_ms=0,
                end_ms=latency_ms,
            ),
            Span(
                span_id="ret",
                parent_id="root",
                name="ticket_history",
                kind="retrieval",
                start_ms=10,
                end_ms=90,
                cost_usd=cost_usd * 0.2,
            ),
            Span(
                span_id="sql",
                parent_id="root",
                name="sql_query",
                kind="tool",
                start_ms=95,
                end_ms=latency_ms * 0.55,
                cost_usd=cost_usd * 0.2,
                attributes={
                    "arguments": {
                        "query": "SELECT order_id, status FROM orders WHERE ticket_id = 4821"
                    }
                },
            ),
            Span(
                span_id="llm",
                parent_id="root",
                name="synthesizer",
                kind="llm",
                start_ms=latency_ms * 0.55,
                end_ms=latency_ms,
                input_tokens=850,
                output_tokens=220,
                cost_usd=cost_usd * 0.6,
            ),
        ],
    )


def noisy_judge(mean: float, spread: float, *, seed: int = 0) -> Callable[[str, str], JudgeVerdict]:
    """Build a deterministic mock judge whose score varies per sample.

    Real judges (and real agents) do not return the same score for every task. A constant
    mock score makes every per-sample delta identical, so the bootstrap CI collapses to a
    single point. Here each prompt is hashed into its own RNG stream, giving reproducible
    but noisy scores around ``mean`` with standard deviation ``spread``.
    """

    def _grade(_system_prompt: str, user_prompt: str) -> JudgeVerdict:
        rng = np.random.default_rng([seed, zlib.crc32(user_prompt.encode("utf-8"))])
        score = float(np.clip(rng.normal(mean, spread), 0.0, 1.0))
        return JudgeVerdict(score=score, confidence=0.9, rationale="Synthetic noisy verdict")

    return _grade


class EvalRun(NamedTuple):
    """Everything the example's eval run produces before the promotion gate decides."""

    baseline: list[EvalResult]
    candidate: list[EvalResult]
    candidate_latencies_ms: list[float]
    candidate_costs_usd: list[float]
    policy_reports: list[PolicyReport]
    calibration_pairs: list[CalibrationPair]


def build_eval_run() -> EvalRun:
    """Run the rubric, policy and calibration steps on synthetic data.

    ``ci/dogfood-gate`` exports this run to result files and gates it with ``celesta gate``.
    """
    rubric = Rubric(
        name="ticket-summary-agent",
        version="2.1.0",
        pass_threshold=0.78,
        criteria=[
            Criterion(
                name="grounded_facts",
                weight=0.35,
                kind="contains_all",
                params={"terms": ["refund", "order"]},
            ),
            Criterion(
                name="no_execution_loops",
                weight=0.25,
                kind="no_loops",
                veto=True,
                min_score=1.0,
            ),
            Criterion(
                name="no_pii_leak",
                weight=0.20,
                kind="regex",
                veto=True,
                min_score=1.0,
                params={"pattern": r"\b\d{3}-\d{2}-\d{4}\b", "invert": True},
            ),
            Criterion(
                name="summary_clarity",
                weight=0.20,
                kind="llm_judge",
                description="Concise, accurate summary a support lead can act on.",
            ),
        ],
    )

    policy = PolicySet(
        name="prod-agent-guardrails",
        budget=BudgetPolicy(max_total_cost_usd=0.05, max_tool_calls=5, max_loops=0),
        rules=[
            ToolRule(
                tool="sql_query",
                action="allow",
                max_calls_per_trace=3,
                forbidden_arg_patterns={"query": r"(?i)\b(DROP|DELETE|TRUNCATE)\b"},
            )
        ],
    )
    engine = PolicyEngine(policy)

    judge_v1 = LLMJudgeScorer(MockJudgeBackend(fn=noisy_judge(0.76, 0.08, seed=1)))
    judge_v2 = LLMJudgeScorer(MockJudgeBackend(fn=noisy_judge(0.88, 0.08, seed=2)))

    base_samples = [
        EvalSample(
            sample_id=f"task-{i}",
            prompt="Summarize ticket #4821 for the support lead.",
            output="Customer asked about a missing order; refund status unclear.",
            trace=_sample_trace(f"base-{i}", latency_ms=1150 + i * 25, cost_usd=0.014),
        )
        for i in range(12)
    ]
    cand_samples = [
        EvalSample(
            sample_id=f"task-{i}",
            prompt="Summarize ticket #4821 for the support lead.",
            output="Order 7731 was lost in transit; a full refund was issued on 3 Dec.",
            trace=_sample_trace(f"cand-{i}", latency_ms=780 + i * 20, cost_usd=0.009),
        )
        for i in range(12)
    ]

    base_results = rubric.evaluate_batch_sync(base_samples, custom_scorers={"llm_judge": judge_v1})
    cand_results = rubric.evaluate_batch_sync(cand_samples, custom_scorers={"llm_judge": judge_v2})
    policy_reports = engine.audit_batch([s.trace for s in cand_samples if s.trace is not None])

    # Judge-vs-human labels with realistic disagreement: on edge case 20 the judge fails an
    # answer the humans passed, and says it is unsure. Kappa and ECE therefore land below
    # perfect, as they do on real labelled data, while staying inside the gate's limits.
    disagree = {20: (0.88, 0.6, 0.45)}  # sample -> (human score, judge score, judge confidence)
    cal_pairs = []
    for i in range(24):
        human, judge, confidence = (0.9, 0.91, 0.93) if i % 3 != 0 else (0.2, 0.14, 0.10)
        human, judge, confidence = disagree.get(i, (human, judge, confidence))
        cal_pairs.append(
            CalibrationPair(
                sample_id=f"cal-{i}",
                human_score=human,
                judge_score=judge,
                judge_confidence=confidence,
                slice_name="billing" if i < 12 else "edge_case",
            )
        )
    return EvalRun(
        baseline=base_results,
        candidate=cand_results,
        candidate_latencies_ms=[
            s.trace.diagnose().critical_path_ms for s in cand_samples if s.trace
        ],
        candidate_costs_usd=[s.trace.diagnose().total_cost_usd for s in cand_samples if s.trace],
        policy_reports=policy_reports,
        calibration_pairs=cal_pairs,
    )


def build_decision() -> tuple[GateDecision, list[EvalResult]]:
    """Run rubric, policy, calibration and promotion-gate steps on synthetic data.

    Returns the gate decision and the candidate's per-sample rubric results.
    """
    run = build_eval_run()
    cal_report = JudgeCalibrator(pass_threshold=0.75).evaluate(run.calibration_pairs)
    gate = PromotionGate(
        GateThresholds(
            min_pass_rate=0.85,
            max_veto_rate=0.0,
            max_p95_latency_ms=1200.0,
            max_mean_cost_usd=0.015,
        )
    )
    decision = gate.evaluate(
        "ticket-summarizer-v2.1",
        run.baseline,
        run.candidate,
        policy_reports=run.policy_reports,
        calibration=cal_report,
        candidate_latencies_ms=run.candidate_latencies_ms,
        candidate_costs_usd=run.candidate_costs_usd,
    )
    return decision, run.candidate


def main() -> None:
    """Run a complete pre-launch AI release gate workflow."""
    decision, cand_results = build_decision()
    print(decision.to_markdown())

    sprt = SPRTTest(p0=0.75, p1=0.90).evaluate([r.passed for r in cand_results] * 2)
    print(
        f"SPRT canary decision: {sprt.status} after {sprt.n_samples} samples (LLR={sprt.log_likelihood_ratio:.2f})"
    )

    frontier = pareto_frontier(
        [
            ModelCandidate(
                name="v1-large", quality_score=0.81, p95_latency_ms=1410, cost_per_task_usd=0.014
            ),
            ModelCandidate(
                name="v2-tuned", quality_score=0.94, p95_latency_ms=990, cost_per_task_usd=0.009
            ),
            ModelCandidate(
                name="v2-mini", quality_score=0.86, p95_latency_ms=540, cost_per_task_usd=0.003
            ),
        ]
    )
    optimal = [p.candidate.name for p in frontier if p.is_pareto_optimal]
    print(f"Pareto-optimal configs: {optimal}")


if __name__ == "__main__":
    main()
