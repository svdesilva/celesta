# celesta

**Composable trace diagnostics, calibrated evaluations, policy guardrails, and statistical ship gates for production AI systems.**

Most AI evaluation tooling falls into one of two traps: fragile one-off prompt scripts or bloated dashboards that obscure the math behind release decisions. `celesta` treats production AI reliability as **five orthogonal, composable primitives**:

```mermaid
flowchart LR
    T[traces<br/>DAG & Loop Diagnostics] --> R[rubrics<br/>Weighted + Veto Evals]
    T --> P[policies<br/>Tool & Budget Guardrails]
    R --> C[calibration<br/>Judge vs. Human Alignment]
    R --> G[gates<br/>Bootstrap CI · SPRT · Pareto]
    P --> G
    C --> G
    G --> M[Decision Memo<br/>SHIP / HOLD / ROLLBACK]
```

!!! tip "Try it without installing anything"
    The [ship-gate playground](https://celesta-studio.netlify.app/) runs the same promotion gate in your browser: import paired eval scores and get a ship, hold or roll back verdict with the statistics behind it. Your data never leaves the page.

## Installation

```bash
pip install "celesta @ git+https://github.com/svdesilva/celesta@v0.4.0"
```

With optional LLM judge backends or plotting extras:

```bash
pip install "celesta[openai,anthropic,gemini,plots] @ git+https://github.com/svdesilva/celesta@v0.4.0"
```

## Why celesta?

- **Execution-aware evaluations:** Evaluate both final outputs and the underlying `TraceGraph` (critical-path latency, ping-pong loops, tool-error cascades).
- **Hard veto semantics:** A hallucinated PII leak or policy violation vetoes a high aggregate average score.
- **Judge calibration first:** Measure Cohen's $\kappa$, Spearman $\rho$, ECE, and slice blind spots before trusting an LLM judge to gate releases.
- **Statistical ship gates:** Replace gut-feel prompt tweaks with paired bootstrap confidence intervals, Wald's SPRT sequential early stopping, and multi-objective Pareto frontiers.
