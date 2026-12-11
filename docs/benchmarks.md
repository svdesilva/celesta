# Benchmarks

All benchmarks are deterministic and reproducible via:

```bash
python benchmarks/run_benchmarks.py
```

This rewrites `benchmarks/results.json` and the plots in `docs/assets/`.

### Drift check in CI

CI reruns every benchmark on each push and pull request and fails if any number moved:

```bash
python benchmarks/run_benchmarks.py --check
```

`--check` recomputes all metrics, draws the plots into a temporary directory, writes nothing,
and compares the fresh metrics against the committed `results.json`. Each metric must match
within an absolute tolerance of `1e-5` (override with `--tolerance`), which absorbs
last-digit float noise but not a real change. Missing or new metrics also count as drift.
The plots are not compared byte for byte, because PNG output varies across matplotlib
versions.

If a change to `celesta` moves a benchmark on purpose, rerun the script without `--check`
and commit `results.json`, the plots and any numbers quoted on this page in the same PR, so
the reviewer sees the change. The same CI job also runs
`python benchmarks/build_noisy_dataset.py --check` for the dataset below.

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

## 3. Public Noisy Judge-vs-Human Dataset (`noisy_judge_v1`)

[`benchmarks/data/noisy_judge_v1.jsonl`](https://github.com/svdesilva/celesta/blob/main/benchmarks/data/noisy_judge_v1.jsonl)
is a small (240 rows, 4 slices), fully synthetic, CC0-licensed benchmark for judge
calibration. Each row carries three simulated annotator labels that disagree on about a
quarter of rows, their majority vote as `human_score`, and a deliberately imperfect judge
score and confidence (noisy, lenient on `tool_use`, harsh on `summarization`,
overconfident). The fields map directly onto `CalibrationPair`:

```python
import json

from celesta.calibration import CalibrationPair, JudgeCalibrator

with open("benchmarks/data/noisy_judge_v1.jsonl", encoding="utf-8") as fh:
    rows = [json.loads(line) for line in fh]

pairs = [
    CalibrationPair(
        sample_id=r["sample_id"],
        human_score=r["human_score"],
        judge_score=r["judge_score"],
        judge_confidence=r["judge_confidence"],
        slice_name=r["slice_name"],
    )
    for r in rows
]
report = JudgeCalibrator(pass_threshold=0.5).evaluate(pairs)
```

How it was generated, its composition and its limitations are documented in the
[datasheet](https://github.com/svdesilva/celesta/blob/main/benchmarks/data/DATASHEET.md).
Per-slice pass rates, annotator agreement and the file's SHA-256 are in
[`noisy_judge_v1.summary.json`](https://github.com/svdesilva/celesta/blob/main/benchmarks/data/noisy_judge_v1.summary.json).
Regenerate both files byte for byte with `python benchmarks/build_noisy_dataset.py`, or
verify them without writing with `python benchmarks/build_noisy_dataset.py --check`.
