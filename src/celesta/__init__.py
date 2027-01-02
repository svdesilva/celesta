"""celesta: Composable reliability, calibration, and ship gates for production AI systems.

The names in ``celesta.__all__`` are the stable, typed public API: they follow semantic
versioning and are pinned by ``tests/test_public_api.py``. Names reachable only through a
submodule are provisional and may change in a minor release. See ``docs/public-api.md``.
"""

from __future__ import annotations

from celesta.adapters import (
    AnthropicJudgeBackend,
    GeminiJudgeBackend,
    JudgeBackend,
    LLMJudgeScorer,
    MockJudgeBackend,
    OpenAIJudgeBackend,
    parse_judge_json,
)
from celesta.calibration import (
    CalibrationPair,
    CalibrationReport,
    JudgeCalibrator,
    MetricInterval,
    ReliabilityBin,
    SliceCalibration,
)
from celesta.gates import (
    BootstrapResult,
    EquivalenceResult,
    GateCheck,
    GateConfig,
    GateDecision,
    GateThresholds,
    ModelCandidate,
    ParetoPoint,
    PromotionGate,
    SegmentResult,
    SPRTResult,
    SPRTStatus,
    SPRTTest,
    Verdict,
    bootstrap_compare,
    equivalence_test,
    pareto_frontier,
)
from celesta.langfuse import load_langfuse, load_langfuse_scores
from celesta.otel import load_otel_genai
from celesta.policies import (
    BudgetPolicy,
    DecisionAction,
    PolicyEngine,
    PolicyReport,
    PolicySet,
    PolicyViolation,
    ToolRule,
)
from celesta.rubrics import (
    Criterion,
    CriterionResult,
    CriterionScorer,
    EvalResult,
    EvalSample,
    JudgeVerdict,
    Rubric,
)
from celesta.traces import (
    LoopFinding,
    MetricDelta,
    Span,
    SpanKind,
    SpanStatus,
    ToolCallDelta,
    TraceDiagnostics,
    TraceDiff,
    TraceGraph,
    TraceSetSummary,
    cluster_traces,
    diff_traces,
)

__version__ = "0.4.0"

__all__ = [
    "AnthropicJudgeBackend",
    "BootstrapResult",
    "BudgetPolicy",
    "CalibrationPair",
    "CalibrationReport",
    "Criterion",
    "CriterionResult",
    "CriterionScorer",
    "DecisionAction",
    "EquivalenceResult",
    "EvalResult",
    "EvalSample",
    "GateCheck",
    "GateConfig",
    "GateDecision",
    "GateThresholds",
    "GeminiJudgeBackend",
    "JudgeBackend",
    "JudgeCalibrator",
    "JudgeVerdict",
    "LLMJudgeScorer",
    "LoopFinding",
    "MetricDelta",
    "MetricInterval",
    "MockJudgeBackend",
    "ModelCandidate",
    "OpenAIJudgeBackend",
    "ParetoPoint",
    "PolicyEngine",
    "PolicyReport",
    "PolicySet",
    "PolicyViolation",
    "PromotionGate",
    "ReliabilityBin",
    "Rubric",
    "SPRTResult",
    "SPRTStatus",
    "SPRTTest",
    "SegmentResult",
    "SliceCalibration",
    "Span",
    "SpanKind",
    "SpanStatus",
    "ToolCallDelta",
    "ToolRule",
    "TraceDiagnostics",
    "TraceDiff",
    "TraceGraph",
    "TraceSetSummary",
    "Verdict",
    "__version__",
    "bootstrap_compare",
    "cluster_traces",
    "diff_traces",
    "equivalence_test",
    "load_langfuse",
    "load_langfuse_scores",
    "load_otel_genai",
    "pareto_frontier",
    "parse_judge_json",
]
