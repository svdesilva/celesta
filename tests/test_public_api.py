"""Pin the typed public API exported from ``celesta.__all__``.

Changing ``FROZEN_API`` is a deliberate API change: it needs a CHANGELOG entry and, for a
removal or rename, a deprecation period (see ``docs/public-api.md``).
"""

from __future__ import annotations

import importlib
import inspect
import typing
from pathlib import Path
from types import ModuleType

import pytest

import celesta

ROOT = Path(__file__).resolve().parents[1]

# Every name in ``celesta.__all__``, grouped by the submodule that defines it.
FROZEN_API: dict[str, tuple[str, ...]] = {
    "adapters": (
        "AnthropicJudgeBackend",
        "GeminiJudgeBackend",
        "JudgeBackend",
        "LLMJudgeScorer",
        "MockJudgeBackend",
        "OpenAIJudgeBackend",
        "parse_judge_json",
    ),
    "calibration": (
        "CalibrationPair",
        "CalibrationReport",
        "JudgeCalibrator",
        "MetricInterval",
        "RaterAgreement",
        "ReliabilityBin",
        "SliceCalibration",
        "rater_agreement",
    ),
    "gates": (
        "BootstrapResult",
        "EquivalenceResult",
        "GateCheck",
        "GateConfig",
        "GateDecision",
        "GateThresholds",
        "ModelCandidate",
        "ParetoPoint",
        "PowerCurve",
        "PowerPoint",
        "PromotionGate",
        "SPRTResult",
        "SPRTStatus",
        "SPRTTest",
        "SegmentResult",
        "Verdict",
        "bootstrap_compare",
        "equivalence_test",
        "pareto_frontier",
    ),
    "langfuse": ("load_langfuse", "load_langfuse_scores"),
    "otel": ("load_otel_genai",),
    "policies": (
        "BudgetPolicy",
        "DecisionAction",
        "PolicyEngine",
        "PolicyReport",
        "PolicySet",
        "PolicyViolation",
        "ToolRule",
    ),
    "rubrics": (
        "Criterion",
        "CriterionResult",
        "CriterionScorer",
        "EvalResult",
        "EvalSample",
        "JudgeVerdict",
        "Rubric",
    ),
    "traces": (
        "LoopFinding",
        "MetricDelta",
        "Span",
        "SpanKind",
        "SpanStatus",
        "ToolCallDelta",
        "TraceDiagnostics",
        "TraceDiff",
        "TraceGraph",
        "TraceSetSummary",
        "cluster_traces",
        "diff_traces",
    ),
}

# Submodule-level helpers that are public in their module but provisional: not re-exported.
PROVISIONAL: dict[str, tuple[str, ...]] = {
    "gates": ("format_config_errors",),
    "langfuse": ("langfuse_observation_to_span",),
    "otel": ("otel_span_to_span",),
}

# ``Literal`` aliases are part of the contract: adding or removing a value is an API change.
FROZEN_LITERALS: dict[str, tuple[str, ...]] = {
    "Verdict": ("SHIP", "HOLD", "ROLLBACK"),
    "SPRTStatus": ("promote", "reject", "continue"),
    "DecisionAction": ("allow", "require_approval", "deny"),
    "SpanKind": ("agent", "llm", "tool", "retrieval", "guardrail", "handoff"),
    "SpanStatus": ("ok", "error", "blocked", "timeout"),
}

MODULES = sorted(FROZEN_API)
EXPORTED = sorted(name for names in FROZEN_API.values() for name in names)
CALLABLES = [name for name in EXPORTED if name not in FROZEN_LITERALS]


def _module(name: str) -> ModuleType:
    return importlib.import_module(f"celesta.{name}")


def _defined_public_names(module: ModuleType) -> set[str]:
    """Public classes and functions defined in ``module`` (not imported into it)."""
    return {
        name
        for name, obj in vars(module).items()
        if not name.startswith("_")
        and (inspect.isclass(obj) or inspect.isfunction(obj))
        and obj.__module__ == module.__name__
    }


def test_top_level_all_is_frozen() -> None:
    assert sorted(celesta.__all__) == sorted([*EXPORTED, "__version__"])
    assert len(celesta.__all__) == len(set(celesta.__all__)), "duplicate names in __all__"


def test_star_import_exposes_exactly_all() -> None:
    namespace: dict[str, object] = {}
    exec("from celesta import *", namespace)
    assert sorted(k for k in namespace if k != "__builtins__") == sorted(celesta.__all__)


@pytest.mark.parametrize("module", MODULES)
def test_submodule_all_is_explicit_and_complete(module: str) -> None:
    mod = _module(module)
    assert hasattr(mod, "__all__"), f"celesta.{module} must declare __all__"
    declared = set(mod.__all__)
    expected = set(FROZEN_API[module]) | set(PROVISIONAL.get(module, ()))
    assert declared == expected
    # A new public class or function must be exported, made private, or listed as provisional.
    assert _defined_public_names(mod) <= declared


@pytest.mark.parametrize("module", MODULES)
def test_top_level_names_are_the_submodule_objects(module: str) -> None:
    mod = _module(module)
    for name in FROZEN_API[module]:
        assert getattr(celesta, name) is getattr(mod, name)


def test_provisional_names_are_not_reexported() -> None:
    for names in PROVISIONAL.values():
        for name in names:
            assert name not in celesta.__all__


@pytest.mark.parametrize("name", sorted(FROZEN_LITERALS))
def test_literal_alias_values_are_frozen(name: str) -> None:
    alias = getattr(celesta, name)
    assert typing.get_origin(alias) is typing.Literal
    assert typing.get_args(alias) == FROZEN_LITERALS[name]


@pytest.mark.parametrize("name", CALLABLES)
def test_exported_name_has_docstring(name: str) -> None:
    doc = inspect.getdoc(getattr(celesta, name))
    assert doc and doc.strip(), f"celesta.{name} needs a docstring"


def _assert_fully_annotated(func: typing.Callable[..., object], label: str) -> None:
    signature = inspect.signature(func)
    for param in signature.parameters.values():
        if param.name in {"self", "cls"}:
            continue
        assert param.annotation is not inspect.Parameter.empty, (
            f"{label}: parameter {param.name!r} is not annotated"
        )
    assert signature.return_annotation is not inspect.Signature.empty, (
        f"{label}: return type is not annotated"
    )


@pytest.mark.parametrize("name", CALLABLES)
def test_exported_signatures_are_fully_annotated(name: str) -> None:
    obj = getattr(celesta, name)
    if inspect.isfunction(obj):
        _assert_fully_annotated(obj, f"celesta.{name}")
        return
    for attr, member in vars(obj).items():
        if attr.startswith("_") and attr != "__init__":
            continue
        func = member.__func__ if isinstance(member, classmethod | staticmethod) else member
        # Skip methods synthesized by the stdlib (e.g. ``Protocol.__init__``).
        if inspect.isfunction(func) and func.__module__.startswith("celesta"):
            _assert_fully_annotated(func, f"celesta.{name}.{attr}")


def test_package_ships_py_typed_marker() -> None:
    assert (ROOT / "src" / "celesta" / "py.typed").is_file()


def test_version_is_a_string_matching_pyproject() -> None:
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert isinstance(celesta.__version__, str)
    assert f'version = "{celesta.__version__}"' in pyproject


def test_public_api_page_lists_every_exported_name() -> None:
    page = (ROOT / "docs" / "public-api.md").read_text(encoding="utf-8")
    missing = [name for name in EXPORTED if f"`{name}`" not in page]
    assert not missing, f"docs/public-api.md is missing: {missing}"
    for names in PROVISIONAL.values():
        for name in names:
            assert name in page
