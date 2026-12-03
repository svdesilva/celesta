# `celesta.gates`

The statistics that turn evaluation results into a release decision:

- `bootstrap_compare`: confidence interval for the candidate-minus-baseline quality delta
  (paired when both lists are the same length).
- `SPRTTest`: Wald's sequential test on a stream of pass/fail outcomes, for canaries that
  should stop as soon as the evidence is clear.
- `pareto_frontier`: which configurations are not beaten on quality, p95 latency and cost
  at once.
- `PromotionGate`: runs the checks below and returns a `GateDecision` with a verdict of
  `SHIP`, `HOLD` or `ROLLBACK` and a Markdown decision memo.

## Usage

```python
import numpy as np

from celesta import (
    EvalResult,
    GateThresholds,
    ModelCandidate,
    PromotionGate,
    SPRTTest,
    bootstrap_compare,
    pareto_frontier,
)

rng = np.random.default_rng(0)
baseline = np.clip(rng.normal(0.80, 0.10, 300), 0, 1)
candidate = np.clip(baseline + rng.normal(0.02, 0.05, 300), 0, 1)  # same 300 prompts

boot = bootstrap_compare(baseline.tolist(), candidate.tolist(), margin=0.02)
assert boot.paired and boot.ci_low < boot.mean_delta < boot.ci_high
print(f"delta {boot.mean_delta:+.3f}, 95% CI [{boot.ci_low:+.3f}, {boot.ci_high:+.3f}]")


def results(scores: np.ndarray) -> list[EvalResult]:
    return [
        EvalResult(
            sample_id=f"s{i}",
            rubric_name="ticket-summary",
            rubric_version="1.2.0",
            overall_score=float(s),
            passed=s >= 0.6,
            veto_triggered=False,
            confidence=1.0,
            criteria=[],
        )
        for i, s in enumerate(scores)
    ]


gate = PromotionGate(
    GateThresholds(min_pass_rate=0.85, max_regression=0.02, max_p95_latency_ms=2500)
)
decision = gate.evaluate(
    "summarizer-v2",
    results(baseline),
    results(candidate),
    candidate_latencies_ms=rng.normal(1400, 300, 300).tolist(),
)
assert decision.verdict == "SHIP", [c.detail for c in decision.checks if not c.passed]
memo = decision.to_markdown()
assert memo.startswith("# Launch Gate Decision Memo")

# Canary: stop as soon as the pass rate is clearly above p1 or below p0.
sprt = SPRTTest(p0=0.75, p1=0.88).evaluate(rng.uniform(size=500) < 0.93)
assert sprt.status == "promote" and sprt.n_samples < 500

frontier = pareto_frontier(
    [
        ModelCandidate(
            name="large", quality_score=0.91, p95_latency_ms=2400, cost_per_task_usd=0.020
        ),
        ModelCandidate(
            name="small", quality_score=0.86, p95_latency_ms=900, cost_per_task_usd=0.004
        ),
        ModelCandidate(
            name="legacy", quality_score=0.84, p95_latency_ms=1600, cost_per_task_usd=0.009
        ),
    ]
)
assert [p.candidate.name for p in frontier if p.is_pareto_optimal] == ["large", "small"]
```

## Gate checks

Every check is a blocker unless noted. Optional checks run only when their input is given.

| Check | Passes when | Input |
|---|---|---|
| `statistical_non_regression` | bootstrap `ci_low ≥ -max_regression` and `mean_delta ≥ min_lift` | always |
| `rubric_pass_rate` | candidate pass rate ≥ `min_pass_rate` | always |
| `hard_veto_rate` | candidate veto rate ≤ `max_veto_rate` | always |
| `policy_guardrails` | denied traces ≤ `max_policy_denies` | `policy_reports` |
| `judge_calibration` | `calibration.is_trustworthy` (a warning if `require_calibrated_judge=False`) | `calibration` |
| `p95_latency_budget` | p95 latency ≤ `max_p95_latency_ms` | `candidate_latencies_ms` and the threshold |
| `mean_cost_budget` | mean cost ≤ `max_mean_cost_usd` | `candidate_costs_usd` and the threshold |

The verdict is `SHIP` when no blocker fails. Otherwise it is `ROLLBACK` if the whole CI is
below zero or the veto rate exceeds `max(0.05, max_veto_rate)`, and `HOLD` if not.

## Reference

::: celesta.gates
    options:
      members_order: source
      show_root_heading: false
