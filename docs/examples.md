# Examples

Run the end-to-end release gate workflow:

```bash
python examples/end_to_end_ship_gate.py
```

The example demonstrates:

1. Constructing agent `TraceGraph` spans with parallel retrieval, SQL tool calls, and LLM synthesis.
2. Enforcing a `PolicySet` with per-trace budgets and SQL guardrails.
3. Grading with a versioned `Rubric` combining deterministic checks, trace loop vetoes, and `LLMJudgeScorer`.
4. Validating judge trustworthiness via `JudgeCalibrator`.
5. Running `PromotionGate`, `SPRTTest`, and `pareto_frontier` to emit an executive Decision Memo.
