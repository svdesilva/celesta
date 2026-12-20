"""celesta: Composable reliability, calibration, and ship gates for production AI systems."""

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
    ReliabilityBin,
    SliceCalibration,
)
from celesta.gates import (
    BootstrapResult,
    GateCheck,
    GateConfig,
    GateDecision,
    GateThresholds,
    ModelCandidate,
    ParetoPoint,
    PromotionGate,
    SegmentResult,
    SPRTResult,
    SPRTTest,
    bootstrap_compare,
    pareto_frontier,
)
from celesta.langfuse import load_langfuse
from celesta.otel import load_otel_genai
from celesta.policies import (
    BudgetPolicy,
    PolicyEngine,
    PolicyReport,
    PolicySet,
    PolicyViolation,
    ToolRule,
)
from celesta.rubrics import (
    Criterion,
    CriterionResult,
    EvalResult,
    EvalSample,
    JudgeVerdict,
    Rubric,
)
from celesta.traces import (
    LoopFinding,
    Span,
    TraceDiagnostics,
    TraceGraph,
    cluster_traces,
)

__version__ = "0.2.0"

__all__ = [
    "AnthropicJudgeBackend",
    "BootstrapResult",
    "BudgetPolicy",
    "CalibrationPair",
    "CalibrationReport",
    "Criterion",
    "CriterionResult",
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
    "SPRTTest",
    "SegmentResult",
    "SliceCalibration",
    "Span",
    "ToolRule",
    "TraceDiagnostics",
    "TraceGraph",
    "__version__",
    "bootstrap_compare",
    "cluster_traces",
    "load_langfuse",
    "load_otel_genai",
    "pareto_frontier",
    "parse_judge_json",
]
