# Public API

`celesta.__all__` is the stable, typed public API. Import from the package root:

```python
from celesta import PromotionGate, Rubric, TraceGraph, Verdict
```

`tests/test_public_api.py` pins this list. Every exported class and function has a
docstring and fully annotated signatures, and the package ships a `py.typed` marker, so
`mypy --strict` and pyright check your code against it.

## What is stable

| Module | Exported names |
| --- | --- |
| `celesta.traces` | `Span`, `TraceGraph`, `TraceDiagnostics`, `LoopFinding`, `cluster_traces`, `diff_traces`, `TraceDiff`, `TraceSetSummary`, `MetricDelta`, `ToolCallDelta`, `SpanKind`, `SpanStatus` |
| `celesta.otel` | `load_otel_genai` |
| `celesta.langfuse` | `load_langfuse`, `load_langfuse_scores` |
| `celesta.rubrics` | `Rubric`, `Criterion`, `CriterionScorer`, `CriterionResult`, `EvalSample`, `EvalResult`, `JudgeVerdict` |
| `celesta.policies` | `PolicySet`, `PolicyEngine`, `PolicyReport`, `PolicyViolation`, `ToolRule`, `BudgetPolicy`, `DecisionAction` |
| `celesta.calibration` | `JudgeCalibrator`, `CalibrationPair`, `CalibrationReport`, `ReliabilityBin`, `SliceCalibration`, `MetricInterval`, `rater_agreement`, `RaterAgreement` |
| `celesta.gates` | `PromotionGate`, `GateThresholds`, `GateConfig`, `GateDecision`, `GateCheck`, `bootstrap_compare`, `BootstrapResult`, `equivalence_test`, `EquivalenceResult`, `SPRTTest`, `SPRTResult`, `pareto_frontier`, `ModelCandidate`, `ParetoPoint`, `SegmentResult`, `PowerCurve`, `PowerPoint`, `Verdict`, `SPRTStatus` |
| `celesta.adapters` | `JudgeBackend`, `LLMJudgeScorer`, `MockJudgeBackend`, `OpenAIJudgeBackend`, `AnthropicJudgeBackend`, `GeminiJudgeBackend`, `parse_judge_json` |

The `Literal` aliases (`Verdict`, `SPRTStatus`, `DecisionAction`, `SpanKind`, `SpanStatus`)
are part of the contract. Annotate your own code with them rather than repeating the
strings. Adding or removing one of their values is an API change.

## What is provisional

These are public in their submodule's `__all__` but not re-exported, and may change in a
minor release:

- `celesta.otel.otel_span_to_span` and `celesta.langfuse.langfuse_observation_to_span`:
  single-span converters used by the importers.
- `celesta.gates.format_config_errors`: turns a `GateConfig` validation error into the
  one-line-per-problem messages that `celesta gate` prints.
- `celesta.cli`: the command-line interface is versioned by its documented commands and
  flags, not as a Python API.

Anything starting with `_` is private.

## How the API changes

- **Additions** land in a minor release with a CHANGELOG entry and an update to
  `FROZEN_API` in `tests/test_public_api.py`.
- **Removals and renames** of a stable name first ship a `DeprecationWarning` for at least
  one minor release, then are removed in a later minor (before 1.0) or the next major
  (after 1.0).
- Before 1.0, a field may be added to a returned model in a minor release; code that
  constructs or compares whole models should expect new optional fields.
