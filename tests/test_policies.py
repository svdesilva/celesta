"""Tests for celesta.policies declarative tool governance and trace budgets."""

from __future__ import annotations

from pathlib import Path

from celesta.policies import BudgetPolicy, PolicyEngine, PolicySet, ToolRule
from celesta.traces import Span, TraceGraph


def test_tool_rule_and_secret_detection(tmp_path: Path) -> None:
    policy = PolicySet(
        name="prod-guard",
        default_action="allow",
        budget=BudgetPolicy(max_total_cost_usd=0.05, max_tool_calls=3, max_loops=0),
        rules=[
            ToolRule(
                tool="sql_query",
                action="allow",
                max_calls_per_trace=2,
                forbidden_arg_patterns={"query": r"(?i)\bDROP\s+TABLE\b"},
            ),
            ToolRule(tool="deploy_*", action="require_approval", reason="Human sign-off required."),
        ],
    )
    yaml_path = tmp_path / "policy.yaml"
    policy.to_yaml(yaml_path)
    loaded = PolicySet.from_yaml(yaml_path)
    engine = PolicyEngine(loaded)

    safe = engine.evaluate_call("sql_query", {"query": "SELECT count(*) FROM accounts"})
    assert safe.allowed is True

    drop = engine.evaluate_call("sql_query", {"query": "DROP TABLE accounts"})
    assert drop.allowed is False
    assert drop.effective_action == "deny"

    deploy = engine.evaluate_call("deploy_model", {"version": "v2"})
    assert deploy.requires_approval is True

    secret = engine.evaluate_call("http_post", {"headers": "Bearer sk-abc12345678901234567890"})
    assert secret.effective_action == "deny"
    assert any(v.code == "SECRET_EXPOSURE" for v in secret.violations)


def test_trace_budget_and_call_limit_audit() -> None:
    policy = PolicySet(
        budget=BudgetPolicy(max_total_cost_usd=0.02, max_tool_calls=2, max_loops=0),
        rules=[ToolRule(tool="search", action="allow", max_calls_per_trace=2)],
    )
    engine = PolicyEngine(policy)
    graph = TraceGraph(
        "tr-over-budget",
        [
            Span(span_id="1", name="search", kind="tool", start_ms=0, end_ms=10, cost_usd=0.01),
            Span(span_id="2", name="search", kind="tool", start_ms=10, end_ms=20, cost_usd=0.01),
            Span(span_id="3", name="search", kind="tool", start_ms=20, end_ms=30, cost_usd=0.01),
        ],
    )
    report = engine.evaluate_trace(graph)
    codes = {v.code for v in report.violations}

    assert report.effective_action == "deny"
    assert "TOOL_CALL_LIMIT" in codes
    assert "BUDGET_COST_EXCEEDED" in codes
    assert "BUDGET_TOOL_CALLS_EXCEEDED" in codes
    assert "LOOP_DETECTED" in codes
