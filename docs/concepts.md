# Architecture & Statistical Foundations

The formulas, assumptions and caveats behind the bootstrap, SPRT and ECE are written out in
[Statistics behind the gate](statistics.md).

## 1. Execution DAG Critical Path (`celesta.traces`)

Agent runs frequently execute retrieval or tool calls concurrently. Summing span durations overcounts latency. `TraceGraph.critical_path()` computes the longest root-to-leaf path through the execution DAG and isolates retry/ping-pong loops via n-gram cycle detection.

## 2. Weighted Rubrics with Veto Criteria (`celesta.rubrics`)

Every `Rubric` enforces $\sum_i w_i = 1.0$. Criteria marked `veto=True` act as non-compensatory safety or reliability invariants: if any veto criterion scores below `min_score`, the sample fails regardless of its weighted aggregate.

## 3. Judge Calibration (`celesta.calibration`)

Before an automated judge gates a release, `JudgeCalibrator` verifies alignment against human ground truth:

- **Cohen's $\kappa$:** Chance-corrected pass/fail agreement.
- **Spearman $\rho$:** Tie-aware rank correlation on continuous scores.
- **Expected Calibration Error (ECE):** Weighted bin discrepancy between judge confidence and empirical human pass rate:

$$
\text{ECE} = \sum_{b=1}^{M} \frac{|B_b|}{N} \left|\text{acc}(B_b) - \text{conf}(B_b)\right|
$$

## 4. Sequential & Bootstrap Ship Gates (`celesta.gates`)

- **Paired Bootstrap CI:** Resamples paired task deltas $d_i = s_{\text{cand}, i} - s_{\text{base}, i}$ to test non-inferiority within margin $\delta$.
- **Wald's SPRT:** Evaluates streaming canary pass/fail observations against boundaries $A = \ln\frac{1-\beta}{\alpha}$ and $B = \ln\frac{\beta}{1-\alpha}$ to stop regressions early without sacrificing Type I/II error guarantees.
- **Pareto Frontier:** Extracts non-dominated model/prompt configurations across `(quality, p95_latency_ms, cost_per_task_usd)`.
