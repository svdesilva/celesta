# Examples

Run the end-to-end release gate workflow:

```bash
python examples/end_to_end_ship_gate.py
```

The example demonstrates:

1. Constructing agent `TraceGraph` spans with parallel retrieval, SQL tool calls, and LLM synthesis.
2. Enforcing a `PolicySet` with per-trace budgets and SQL guardrails.
3. Grading with a versioned `Rubric` combining deterministic checks, trace loop vetoes, and `LLMJudgeScorer`.
   The mock judge is seeded but noisy (each prompt gets its own score around a mean), so
   per-sample quality varies the way it does with a real judge.
4. Validating judge trustworthiness via `JudgeCalibrator`.
5. Running `PromotionGate`, `SPRTTest`, and `pareto_frontier` to emit an executive Decision Memo.

!!! note "Why the example uses noisy scores"
    A paired bootstrap resamples the per-sample differences `candidate - baseline`. If every
    sample has the same score, every difference is identical and the confidence interval has
    zero width, which overstates certainty. Use realistic, varying per-sample scores (or real
    judge output) when trying the gate on your own data.
