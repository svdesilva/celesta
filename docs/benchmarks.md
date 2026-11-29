# Benchmarks

All benchmarks are deterministic and reproducible via:

```bash
python benchmarks/run_benchmarks.py
```

## 1. Sequential Rollout Gating (SPRT) vs. Fixed Horizon ($N = 200$)

Across 250 Monte Carlo trials per scenario ($p_0 = 0.75$, $p_1 = 0.88$, $\alpha = 0.05$, $\beta = 0.10$), `celesta.gates.SPRTTest` reaches statistically controlled decisions in **14–37 samples** instead of waiting for a fixed 200-sample evaluation run:

| Scenario | Mean Stopping $N$ | Fixed Horizon $N$ | Sample Savings | Decision Accuracy |
|---|---:|---:|---:|---:|
| Regression ($p = 0.62$) | `14.4` | `200` | **92.8%** | `100.0%` |
| Baseline ($p = 0.75$) | `36.5` | `200` | **81.8%** | `97.2%` |
| Strong Lift ($p = 0.91$) | `36.2` | `200` | **81.9%** | `96.8%` |

![Sequential Rollout Gating](assets/sprt_stopping.png)

## 2. Judge Calibration & Multi-Objective Pareto Frontier

- **Reliability Calibration ($n = 500$):** `JudgeCalibrator` distinguishes a well-calibrated judge (`ECE = 0.025`) from an overconfident judge (`ECE = 0.233`) before releasing automated ship gates.
- **Pareto Frontier:** `pareto_frontier` isolates the **3** non-dominated configs (`tiny-fast`, `mini-balanced`, `frontier-tuned`) while pruning dominated models (`legacy-heavy`, `unprompted-xl`) that cost more and perform worse.

![Calibration and Pareto Frontier](assets/pareto_calibration.png)
