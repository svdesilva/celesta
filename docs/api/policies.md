# `celesta.policies`

A `PolicySet` declares which tools an agent may call, with which arguments, and how
much a single trace may spend. `PolicyEngine` checks one tool call before it runs
(`evaluate_call`) or audits a finished `TraceGraph` (`evaluate_trace`). When several
rules fire, the strictest action wins: `deny` over `require_approval` over `allow`.

## Usage

```python
from celesta import BudgetPolicy, PolicyEngine, PolicySet, Span, ToolRule, TraceGraph

policy = PolicySet(
    name="support-agent",
    default_action="deny",
    budget=BudgetPolicy(max_total_cost_usd=0.05, max_tool_calls=5),
    rules=[
        ToolRule(tool="kb_*", action="allow"),
        ToolRule(
            tool="sql_query",
            action="allow",
            max_calls_per_trace=2,
            forbidden_arg_patterns={"query": r"(?i)\b(drop|delete|update)\b"},
        ),
        ToolRule(
            tool="issue_refund", action="require_approval", reason="Refunds need a human sign-off."
        ),
    ],
)
engine = PolicyEngine(policy)

assert engine.evaluate_call("kb_search", {"q": "password reset"}).allowed
assert engine.evaluate_call("issue_refund").requires_approval
blocked = engine.evaluate_call("sql_query", {"query": "DROP TABLE tickets"})
assert blocked.effective_action == "deny"
assert blocked.violations[0].code == "ARG_FORBIDDEN_PATTERN"
assert engine.evaluate_call("send_email").effective_action == "deny"  # default_action

# Tool arguments recorded on spans under attributes["arguments"] are checked too.
trace = TraceGraph(
    "t1",
    [
        Span(
            span_id="a",
            name="sql_query",
            kind="tool",
            start_ms=0,
            end_ms=5,
            attributes={"arguments": {"query": "SELECT 1"}},
        ),
        Span(span_id="b", name="sql_query", kind="tool", start_ms=5, end_ms=10),
        Span(span_id="c", name="sql_query", kind="tool", start_ms=10, end_ms=15),
    ],
)
report = engine.evaluate_trace(trace)
assert not report.allowed
assert {v.code for v in report.violations} == {"TOOL_CALL_LIMIT", "LOOP_DETECTED"}
```

Tool patterns match exactly, `*` for everything, or a prefix ending in `*`. Exact matches
take precedence over prefix matches. With `scan_secrets=True` (the default) any argument
that looks like an API key or private key is denied with `SECRET_EXPOSURE`.
`PolicySet.from_yaml` and `PolicySet.to_yaml` round-trip the same structure.

## Violation codes

| Code | Raised when |
|---|---|
| `TOOL_RULE_ACTION` | The matching rule (or `default_action`) is not `allow` |
| `ARG_ALLOWLIST_MISMATCH` | An argument does not fully match its `allowed_arg_patterns` regex |
| `ARG_FORBIDDEN_PATTERN` | An argument matches a `forbidden_arg_patterns` regex |
| `SECRET_EXPOSURE` | Arguments contain something that looks like a credential |
| `TOOL_CALL_LIMIT` | A tool is called more than `max_calls_per_trace` times |
| `BUDGET_COST_EXCEEDED`, `BUDGET_TOKENS_EXCEEDED`, `BUDGET_LATENCY_EXCEEDED`, `BUDGET_TOOL_CALLS_EXCEEDED` | A trace exceeds its `BudgetPolicy` |
| `LOOP_DETECTED` | A trace has more loops than `max_loops` (default 0) |

## Reference

::: celesta.policies
    options:
      members_order: source
      show_root_heading: false
