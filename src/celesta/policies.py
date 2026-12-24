"""Declarative tool governance, argument constraints, and trace budget policies."""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field

from celesta.traces import TraceGraph

__all__ = [
    "BudgetPolicy",
    "DecisionAction",
    "PolicyEngine",
    "PolicyReport",
    "PolicySet",
    "PolicyViolation",
    "ToolRule",
]

DecisionAction = Literal["allow", "require_approval", "deny"]

DEFAULT_SECRET_PATTERNS: tuple[str, ...] = (
    r"sk-[A-Za-z0-9]{20,}",
    r"ghp_[A-Za-z0-9]{20,}",
    r"AKIA[0-9A-Z]{16}",
    r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----",
)


class ToolRule(BaseModel):
    """Governance rule targeting a tool or fnmatch-style tool name."""

    tool: str
    action: DecisionAction = "allow"
    max_calls_per_trace: int | None = None
    allowed_arg_patterns: dict[str, str] = Field(default_factory=dict)
    forbidden_arg_patterns: dict[str, str] = Field(default_factory=dict)
    reason: str = ""


class BudgetPolicy(BaseModel):
    """Per-trace operational ceilings."""

    max_total_cost_usd: float | None = None
    max_total_tokens: int | None = None
    max_duration_ms: float | None = None
    max_tool_calls: int | None = None
    max_loops: int | None = 0


class PolicySet(BaseModel):
    """Versioned collection of tool rules and execution budgets."""

    version: str = "1.0"
    name: str = "default-policy"
    default_action: DecisionAction = "allow"
    scan_secrets: bool = True
    budget: BudgetPolicy = Field(default_factory=BudgetPolicy)
    rules: list[ToolRule] = Field(default_factory=list)

    @classmethod
    def from_yaml(cls, path: str | Path) -> PolicySet:
        """Load a PolicySet definition from a YAML file."""
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        return cls.model_validate(raw)

    def to_yaml(self, path: str | Path) -> None:
        """Persist this PolicySet to YAML."""
        Path(path).write_text(
            yaml.safe_dump(self.model_dump(mode="json"), sort_keys=False),
            encoding="utf-8",
        )


class PolicyViolation(BaseModel):
    """A single policy breach or escalation trigger."""

    code: str
    action: DecisionAction
    target: str
    message: str
    span_id: str | None = None


class PolicyReport(BaseModel):
    """Aggregated policy evaluation result for a tool call or trace."""

    allowed: bool
    effective_action: DecisionAction
    violations: list[PolicyViolation] = Field(default_factory=list)

    @property
    def requires_approval(self) -> bool:
        """True when execution is gated on human approval rather than hard-denied."""
        return self.effective_action == "require_approval"


def _matches_tool(pattern: str, tool_name: str) -> bool:
    if pattern == "*" or pattern == tool_name:
        return True
    if pattern.endswith("*"):
        return tool_name.startswith(pattern[:-1])
    return False


def _combine_action(current: DecisionAction, incoming: DecisionAction) -> DecisionAction:
    rank = {"allow": 0, "require_approval": 1, "deny": 2}
    return incoming if rank[incoming] > rank[current] else current


class PolicyEngine:
    """Evaluates individual tool calls and complete TraceGraphs against a PolicySet."""

    def __init__(self, policy: PolicySet) -> None:
        self.policy = policy
        self._secret_regexes = [re.compile(pat) for pat in DEFAULT_SECRET_PATTERNS]

    def _find_rule(self, tool_name: str) -> ToolRule | None:
        exact = next((r for r in self.policy.rules if r.tool == tool_name), None)
        if exact is not None:
            return exact
        return next((r for r in self.policy.rules if _matches_tool(r.tool, tool_name)), None)

    def _check_arguments(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        rule: ToolRule | None,
        span_id: str | None = None,
    ) -> list[PolicyViolation]:
        violations: list[PolicyViolation] = []
        if self.policy.scan_secrets:
            serialized = repr(arguments)
            for secret_re in self._secret_regexes:
                if secret_re.search(serialized):
                    violations.append(
                        PolicyViolation(
                            code="SECRET_EXPOSURE",
                            action="deny",
                            target=tool_name,
                            message="Potential credential or private key detected in tool arguments.",
                            span_id=span_id,
                        )
                    )
                    break

        if rule is None:
            return violations

        for arg_name, pattern in rule.allowed_arg_patterns.items():
            if arg_name not in arguments:
                continue
            val = str(arguments[arg_name])
            if not re.fullmatch(pattern, val):
                violations.append(
                    PolicyViolation(
                        code="ARG_ALLOWLIST_MISMATCH",
                        action="deny",
                        target=f"{tool_name}.{arg_name}",
                        message=f"Argument {arg_name!r} failed allowed pattern {pattern!r}.",
                        span_id=span_id,
                    )
                )

        for arg_name, pattern in rule.forbidden_arg_patterns.items():
            if arg_name not in arguments:
                continue
            val = str(arguments[arg_name])
            if re.search(pattern, val):
                violations.append(
                    PolicyViolation(
                        code="ARG_FORBIDDEN_PATTERN",
                        action="deny",
                        target=f"{tool_name}.{arg_name}",
                        message=f"Argument {arg_name!r} matched forbidden pattern {pattern!r}.",
                        span_id=span_id,
                    )
                )

        return violations

    def evaluate_call(
        self,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
        span_id: str | None = None,
    ) -> PolicyReport:
        """Evaluate a single tool invocation before execution."""
        args = arguments or {}
        rule = self._find_rule(tool_name)
        action: DecisionAction = rule.action if rule is not None else self.policy.default_action
        violations: list[PolicyViolation] = []

        if action != "allow":
            violations.append(
                PolicyViolation(
                    code="TOOL_RULE_ACTION",
                    action=action,
                    target=tool_name,
                    message=(
                        rule.reason if rule and rule.reason else f"Tool {tool_name!r} -> {action}."
                    ),
                    span_id=span_id,
                )
            )

        arg_violations = self._check_arguments(tool_name, args, rule, span_id=span_id)
        for v in arg_violations:
            action = _combine_action(action, v.action)
        violations.extend(arg_violations)

        return PolicyReport(
            allowed=(action == "allow"),
            effective_action=action,
            violations=violations,
        )

    def evaluate_trace(self, graph: TraceGraph) -> PolicyReport:
        """Audit an entire TraceGraph against tool rules, call limits, and budgets."""
        effective: DecisionAction = "allow"
        violations: list[PolicyViolation] = []
        tool_counts: dict[str, int] = {}

        tool_spans = [s for s in graph.spans if s.kind == "tool"]
        for span in tool_spans:
            tool_counts[span.name] = tool_counts.get(span.name, 0) + 1
            raw_args = span.attributes.get("arguments", {})
            args = raw_args if isinstance(raw_args, dict) else {}
            call_report = self.evaluate_call(span.name, args, span_id=span.span_id)
            effective = _combine_action(effective, call_report.effective_action)
            violations.extend(call_report.violations)

            rule = self._find_rule(span.name)
            if (
                rule is not None
                and rule.max_calls_per_trace is not None
                and tool_counts[span.name] > rule.max_calls_per_trace
            ):
                violations.append(
                    PolicyViolation(
                        code="TOOL_CALL_LIMIT",
                        action="deny",
                        target=span.name,
                        message=(
                            f"Tool {span.name!r} exceeded max_calls_per_trace="
                            f"{rule.max_calls_per_trace}."
                        ),
                        span_id=span.span_id,
                    )
                )
                effective = _combine_action(effective, "deny")

        diag = graph.diagnose()
        budget = self.policy.budget

        if (
            budget.max_total_cost_usd is not None
            and diag.total_cost_usd > budget.max_total_cost_usd
        ):
            violations.append(
                PolicyViolation(
                    code="BUDGET_COST_EXCEEDED",
                    action="deny",
                    target="trace.cost",
                    message=(
                        f"Trace cost ${diag.total_cost_usd:.4f} exceeded "
                        f"${budget.max_total_cost_usd:.4f}."
                    ),
                )
            )
            effective = _combine_action(effective, "deny")

        total_tokens = diag.total_input_tokens + diag.total_output_tokens
        if budget.max_total_tokens is not None and total_tokens > budget.max_total_tokens:
            violations.append(
                PolicyViolation(
                    code="BUDGET_TOKENS_EXCEEDED",
                    action="deny",
                    target="trace.tokens",
                    message=f"Trace tokens {total_tokens} exceeded {budget.max_total_tokens}.",
                )
            )
            effective = _combine_action(effective, "deny")

        if budget.max_duration_ms is not None and diag.critical_path_ms > budget.max_duration_ms:
            violations.append(
                PolicyViolation(
                    code="BUDGET_LATENCY_EXCEEDED",
                    action="deny",
                    target="trace.latency",
                    message=(
                        f"Critical path {diag.critical_path_ms:.1f}ms exceeded "
                        f"{budget.max_duration_ms:.1f}ms."
                    ),
                )
            )
            effective = _combine_action(effective, "deny")

        if budget.max_tool_calls is not None and len(tool_spans) > budget.max_tool_calls:
            violations.append(
                PolicyViolation(
                    code="BUDGET_TOOL_CALLS_EXCEEDED",
                    action="deny",
                    target="trace.tool_calls",
                    message=f"Tool call count {len(tool_spans)} exceeded {budget.max_tool_calls}.",
                )
            )
            effective = _combine_action(effective, "deny")

        if budget.max_loops is not None and len(diag.loops) > budget.max_loops:
            violations.append(
                PolicyViolation(
                    code="LOOP_DETECTED",
                    action="deny",
                    target="trace.loops",
                    message=f"Detected {len(diag.loops)} execution loop(s); max allowed is {budget.max_loops}.",
                )
            )
            effective = _combine_action(effective, "deny")

        return PolicyReport(
            allowed=(effective == "allow"),
            effective_action=effective,
            violations=violations,
        )

    def audit_batch(self, graphs: Sequence[TraceGraph]) -> list[PolicyReport]:
        """Audit a batch of traces against the configured policy."""
        return [self.evaluate_trace(g) for g in graphs]
