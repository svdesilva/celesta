<div align="center">

# celesta

**Composable trace diagnostics, calibrated evaluations, policy guardrails, and statistical ship gates for production AI systems.**

[![CI](https://github.com/svdesilva/celesta/actions/workflows/ci.yml/badge.svg)](https://github.com/svdesilva/celesta/actions/workflows/ci.yml)
[![Docs](https://github.com/svdesilva/celesta/actions/workflows/docs.yml/badge.svg)](https://github.com/svdesilva/celesta/actions/workflows/docs.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-7c3aed.svg)](https://www.python.org/downloads/)
[![Typed](https://img.shields.io/badge/typing-mypy%20strict-0ea5e9.svg)](https://mypy-lang.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-10b981.svg)](LICENSE)

[Try it in your browser](https://celesta-studio.netlify.app/) · [Documentation](https://svdesilva.github.io/celesta/) · [Architecture & Math](docs/concepts.md) · [Benchmarks](docs/benchmarks.md) · [End-to-End Example](examples/end_to_end_ship_gate.py)

</div>

---

Shipping AI products fails in predictable ways: uncalibrated LLM judges rubber-stamp regressions, retry loops silently burn token budgets, and teams promote prompt changes off noisy point averages.

**celesta** replaces ad-hoc eval scripts with **five orthogonal, composable primitives** that turn raw agent telemetry into statistically defensible **SHIP / HOLD / ROLLBACK** decisions.

```mermaid
flowchart LR
    T[traces<br/>DAG · Critical Path · Loops] --> R[rubrics<br/>Weighted + Hard-Veto Evals]
    T --> P[policies<br/>Tool Rules · Budget Caps]
    R --> C[calibration<br/>Kappa · Spearman · ECE]
    R --> G[gates<br/>Bootstrap CI · SPRT · Pareto]
    P --> G
    C --> G
    G --> M[Decision Memo<br/>SHIP / HOLD / ROLLBACK]
```

**Try the gate without installing anything:** the [ship-gate playground](https://celesta-studio.netlify.app/) runs the same promotion gate in your browser. Import paired eval scores with any column names and get the verdict, the bootstrap interval, per-slice results, the cases that moved most, and a decision memo or JSON. Nothing leaves your browser; the source is in [`playground/`](playground/).

**Or work through a release locally with celesta Studio:** `pip install "celesta[studio]"` and `celesta studio` open a small web app for trace timelines, blind pass/fail labeling, judge calibration and the decision memo, all computed by the library. See the [Studio guide](docs/studio.md).

## Quickstart

```bash
pip install "celesta @ git+https://github.com/svdesilva/celesta@v0.4.0"
```

Already have agent traces? Load an OpenTelemetry GenAI or Langfuse export with
`celesta.otel.load_otel_genai` or `celesta.langfuse.load_langfuse` and run the same diagnostics on them.
Langfuse scores (a human annotation and a judge eval on the same traces) become calibration pairs
with `celesta.langfuse.load_langfuse_scores`.

```python
from celesta import (
    CalibrationPair,
    Criterion,
    EvalSample,
    GateThresholds,
    JudgeCalibrator,
    PolicyEngine,
    PolicySet,
    PromotionGate,
    Rubric,
    Span,
    ToolRule,
    TraceGraph,
)

# 1. Parse execution spans into a DAG and audit tool + budget policies
trace = TraceGraph(
    "run-42",
    [
        Span(span_id="root", name="orchestrator", kind="agent", start_ms=0, end_ms=780),
        Span(
            span_id="sql",
            parent_id="root",
            name="sql_query",
            kind="tool",
            start_ms=40,
            end_ms=310,
            cost_usd=0.003,
        ),
        Span(
            span_id="llm",
            parent_id="root",
            name="synthesizer",
            kind="llm",
            start_ms=320,
            end_ms=780,
            cost_usd=0.006,
        ),
    ],
)
policy_report = PolicyEngine(
    PolicySet(rules=[ToolRule(tool="sql_query", action="allow", max_calls_per_trace=3)])
).evaluate_trace(trace)

# 2. Score with a weight-normalized Rubric + hard-veto reliability checks
rubric = Rubric(
    name="ticket-summary",
    pass_threshold=0.75,
    criteria=[
        Criterion(
            name="grounded_terms",
            weight=0.6,
            kind="contains_all",
            params={"terms": ["refund", "order"]},
        ),
        Criterion(name="no_loops", weight=0.4, kind="no_loops", veto=True, min_score=1.0),
    ],
)
cand_evals = rubric.evaluate_batch_sync(
    [
        EvalSample(
            sample_id="s1",
            prompt="Summarize ticket",
            output="Refund issued for the lost order.",
            trace=trace,
        )
    ]
)

# 3. Verify judge calibration & emit a statistical Launch Gate Decision Memo
cal = JudgeCalibrator().evaluate(
    [
        CalibrationPair(
            sample_id=f"c{i}",
            human_score=0.9 if i % 2 == 0 else 0.1,
            judge_score=0.92 if i % 2 == 0 else 0.08,
        )
        for i in range(20)
    ]
)
decision = PromotionGate(GateThresholds(min_pass_rate=0.80)).evaluate(
    "agent-v2",
    baseline_results=cand_evals,
    candidate_results=cand_evals,
    policy_reports=[policy_report],
    calibration=cal,
)
print(decision.to_markdown())
```

## Composable Primitives

| Module | Responsibility | Key Capabilities |
|---|---|---|
| [`celesta.traces`](src/celesta/traces.py) | Execution DAG telemetry | Critical-path latency across parallel branches, n-gram retry/ping-pong loop detection, cost attribution, structural clustering, trace-set diffs |
| [`celesta.rubrics`](src/celesta/rubrics.py) | Composable evaluations | Versioned YAML rubrics ($\sum w_i = 1$), deterministic & trace-aware checks, hard-veto criteria, async batch execution |
| [`celesta.policies`](src/celesta/policies.py) | Tool & budget governance | Allow/deny/approval rules, regex parameter constraints, credential leak scanning, per-trace cost/token/call caps |
| [`celesta.calibration`](src/celesta/calibration.py) | Judge trustworthiness | Cohen's $\kappa$, tie-aware Spearman $\rho$, Expected Calibration Error (ECE), slice-level blind-spot warnings |
| [`celesta.gates`](src/celesta/gates.py) | Statistical ship gates | Paired bootstrap CIs, Wald's SPRT canary stopping, 3D Pareto frontier (`quality`, `latency`, `cost`), Markdown Decision Memos |
| [`celesta.adapters`](src/celesta/adapters.py) | Model-agnostic backends | Lazy async adapters for OpenAI, Anthropic, Google Gemini, plus deterministic offline `MockJudgeBackend` |

## Benchmarks

Reproducible via [`benchmarks/run_benchmarks.py`](benchmarks/run_benchmarks.py):

- **Sequential Canary Gating (SPRT):** Detects a 13-point regression ($p=0.62$ vs $p_0=0.75$) in **14.4 samples on average** with **100.0% accuracy**—saving **92.8%** of evaluation budget compared to a fixed $N=200$ horizon.
- **Calibration & Pareto Selection:** Separates calibrated judges (`ECE = 0.025`) from overconfident judges (`ECE = 0.233`) and isolates the exact Pareto-optimal model configurations across quality, P95 latency, and cost.

<p align="center">
  <img src="docs/assets/sprt_stopping.png" alt="SPRT Sequential Stopping Benchmark" width="49%" />
  <img src="docs/assets/pareto_calibration.png" alt="Calibration and Pareto Frontier" width="49%" />
</p>

## CLI Usage

```bash
celesta trace path/to/traces.jsonl
celesta trace v1.jsonl --diff v2.jsonl --markdown diff.md
celesta policy policy.yaml path/to/traces.jsonl
celesta calibrate pairs.json --threshold 0.75
celesta gate celesta.yml baseline.jsonl candidate.jsonl --markdown memo.md --json decision.json
```

`celesta gate` exits 0 on `SHIP` and 1 on `HOLD` or `ROLLBACK`, so it can fail a CI job directly.
See the [command-line docs](docs/cli.md) for the config and result-file formats, and
[`examples/gate/`](examples/gate/) for a runnable synthetic example.

In GitHub Actions, the composite action in this repo runs the gate and writes the memo to the
job summary:

```yaml
- uses: svdesilva/celesta@main
  with:
    config: celesta.yml
    baseline: evals/baseline.jsonl
    candidate: evals/candidate.jsonl
```

See the [GitHub Action docs](docs/github-action.md) for every input and output.

The same gate runs inside pytest: installing celesta registers a plugin with a `celesta_gate`
fixture and `assert_ship()`, configured by `pytest --celesta-gate celesta.yml`. See the
[pytest plugin docs](docs/api/pytest_plugin.md).

## Development

```bash
uv venv && source .venv/bin/activate
uv pip install -e ".[dev,docs,plots]"
ruff check src tests examples benchmarks
mypy src
pytest --cov=celesta
mkdocs build --strict
```

## License

MIT — see [LICENSE](LICENSE).
