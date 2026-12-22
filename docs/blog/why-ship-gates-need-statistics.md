# Why ship gates need statistics

*By Sandesh de Silva*

Most AI release decisions still come down to one line in a spreadsheet: the new prompt or
model scored 0.81 on the eval set, the old one scored 0.79, ship it. That rule feels
rigorous because it uses a number. It is not. An eval set is a sample, LLM-judge scores are
noisy, and a canary is a stream that someone has to decide when to stop watching. Each of
those has a known statistical answer, and skipping it has a measurable cost.

This post puts numbers on that cost. Every code block below runs in CI against the
installed `celesta` package, on synthetic data, so the figures in the prose cannot drift
from the code. The formulas behind each method are on the [Statistics](../statistics.md)
page; this post is about why you would want them.

## 1. "The average went up" ships regressions

Take an eval set of tasks whose difficulty varies a lot (some tasks score 0.3, some 0.95)
and a judge whose per-task score wobbles by about 0.15 from run to run. Now compare two
release rules many times over, on fresh synthetic eval runs each time:

- **Naive:** ship if the candidate's mean score is higher than the baseline's.
- **Gate:** ship if the lower end of the paired bootstrap 95% interval for
  `candidate - baseline` is above `-max_regression` and the mean change is at least
  `min_lift`. This is the `statistical_non_regression` check in `PromotionGate`, with its
  default thresholds (a 2-point margin).

```python
import numpy as np

from celesta.gates import GateThresholds, bootstrap_compare

T = GateThresholds()  # max_regression=0.02, min_lift=-0.02


def ship_rates(true_effect: float, n_tasks: int, trials: int = 200) -> tuple[float, float]:
    """Fraction of simulated eval runs that each rule ships."""
    rng = np.random.default_rng(2026)
    naive = gate = 0
    for _ in range(trials):
        difficulty = rng.uniform(0.3, 0.95, n_tasks)
        base = np.clip(difficulty + rng.normal(0, 0.15, n_tasks), 0, 1)
        cand = np.clip(difficulty + true_effect + rng.normal(0, 0.15, n_tasks), 0, 1)
        r = bootstrap_compare(
            base.tolist(), cand.tolist(), margin=T.max_regression, n_resamples=1000
        )
        naive += r.mean_delta > 0
        gate += r.ci_low >= -T.max_regression and r.mean_delta >= T.min_lift
    return naive / trials, gate / trials


# A real 4-point regression, judged on 25 tasks.
assert ship_rates(-0.04, 25) == (0.205, 0.01)
# A change that does nothing, on 25 tasks: the naive rule flips a coin.
assert ship_rates(0.0, 25) == (0.53, 0.12)
# A real 3-point improvement, on 400 tasks: the gate ships it.
assert ship_rates(0.03, 400) == (0.995, 0.995)
```

The full grid (200 simulated eval runs per cell):

| True effect | Tasks | Naive ships | Gate ships |
|---|---:|---:|---:|
| 4-point regression | 25 | 20.5% | 1.0% |
| no change | 25 | 53.0% | 12.0% |
| 3-point improvement | 25 | 79.5% | 27.5% |
| 4-point regression | 100 | 1.5% | 0.0% |
| no change | 100 | 48.5% | 19.0% |
| 3-point improvement | 100 | 91.5% | 71.0% |
| 4-point regression | 400 | 0.0% | 0.0% |
| no change | 400 | 51.5% | 52.0% |
| 3-point improvement | 400 | 99.5% | 99.5% |

Three things stand out.

**On a small eval set, the naive rule ships one regression in five.** Twenty-five tasks is
not an unusual size for a hand-labelled set, and at that size noise alone makes a 4-point
regression look like an improvement 20.5% of the time. The gate ships it 1% of the time.

**The gate's main output on a small set is "not enough evidence".** With 25 tasks it holds
most real improvements too. That is not the gate being timid: the interval is honestly wide,
and it is telling you to label more tasks. At 400 tasks it ships the 3-point improvement as
often as the naive rule does, and still never ships the regression.

**Sample size is a decision, not an accident.** You can read off this table how many tasks
you need before a 2-point margin means anything. Without the interval you cannot even ask
the question.

The interval is *paired*: both runs score the same tasks, and the bootstrap resamples
per-task differences, so the large spread in task difficulty cancels out. Comparing two
unpaired averages on the same data gives a much wider interval and holds even more often;
the [Statistics](../statistics.md#1-paired-bootstrap-confidence-interval) page shows by how
much.

## 2. Canaries need a stopping rule

The second place point estimates fail is the canary. A fixed plan ("route 200 requests,
then look at the pass rate") has two problems. If the candidate is bad, you serve a bad
experience to all 200 users before anyone looks. And if someone does look early and stops
when it looks good, the error rate of the plan is no longer what anyone thinks it is.

Wald's sequential probability ratio test (SPRT) is built for exactly this: it looks after
every observation and stops as soon as the evidence is strong enough either way, with error
rates fixed in advance. `SPRTTest` defaults to "not good enough" at a 75% pass rate and
"good enough" at 88%, with $\alpha = 0.05$ and $\beta = 0.10$.

```python
import numpy as np

from celesta.gates import SPRTTest

sprt = SPRTTest()  # p0=0.75, p1=0.88, alpha=0.05, beta=0.10
rng = np.random.default_rng(11)


def run_canaries(true_pass_rate: float, streams: int = 500) -> tuple[float, dict[str, int]]:
    """Mean observations until SPRT stops, and how often it ends in each status."""
    stopped_at, outcomes = [], {"promote": 0, "reject": 0, "continue": 0}
    for _ in range(streams):
        stream = (rng.random(200) < true_pass_rate).tolist()  # a 200-request budget
        result = sprt.evaluate(stream)
        stopped_at.append(result.n_samples)
        outcomes[result.status] += 1
    return float(np.mean(stopped_at)), outcomes


# A regressed candidate (62% pass rate) is rejected every time, after ~14 requests.
mean_n, outcomes = run_canaries(0.62)
assert outcomes == {"promote": 0, "reject": 500, "continue": 0}
assert 13 < mean_n < 15

# A strong candidate (91%) is promoted 98.8% of the time, after ~37 requests.
mean_n, outcomes = run_canaries(0.91)
assert outcomes["promote"] == 494 and outcomes["continue"] == 0
assert 36 < mean_n < 38
```

Against a 200-request fixed plan, the SPRT exposed about 14 users on average to the
regressed candidate instead of 200, and never got the call wrong. It reached a decision on
the strong candidate after about 37 requests, wrongly rejecting it in 6 of 500 runs, which
is inside the 10% $\beta$ it was configured for. The asymmetry is the point: a failure is
much stronger evidence against "88% pass rate" than a pass is evidence for it, so bad
canaries are stopped fastest. The [benchmarks](../benchmarks.md) measure the same
stopping times on the committed simulation.

## 3. A gate is only as good as its judge

Both sections above assume the scores mean what they say. In practice most of them come from
an LLM judge, and a judge that disagrees with people quietly rewrites the gate's thresholds.

The public `noisy_judge_v1` set ships with celesta: 240 synthetic responses, a majority-vote
human label for each and a deliberately biased judge. Run from a clone of the repository:

```python
import json
from pathlib import Path

from celesta.calibration import CalibrationPair, JudgeCalibrator

rows = Path("benchmarks/data/noisy_judge_v1.jsonl").read_text(encoding="utf-8").splitlines()
fields = ("sample_id", "human_score", "judge_score", "judge_confidence", "slice_name")
pairs = [CalibrationPair(**{k: json.loads(r)[k] for k in fields}) for r in rows if r]
report = JudgeCalibrator(pass_threshold=0.5).evaluate(pairs)

assert round(report.false_pass_rate, 3) == 0.212  # passes 1 in 5 responses humans failed
assert round(report.false_fail_rate, 3) == 0.096
assert not report.is_trustworthy

# If the judge errs at the same rates on both runs, a true change in pass rate shows up
# shrunk by this factor: measured delta = true delta * (1 - false_pass - false_fail).
shrink = 1 - report.false_pass_rate - report.false_fail_rate
assert round(shrink, 2) == 0.69
# So a 2-point margin on the judge's pass rate tolerates a ~2.9-point true regression.
assert round(0.02 / shrink, 3) == 0.029
```

Write $p$ for a system's true pass rate. A judge with false-pass rate $f_p$ and false-fail
rate $f_f$ reports $p(1 - f_f) + (1 - p) f_p$, so a change $\Delta p$ shows up as
$\Delta p\,(1 - f_p - f_f)$. With this judge, every regression looks about 30% smaller than
it is, and the gate's 2-point non-inferiority margin silently becomes a 2.9-point one. The
bootstrap interval is computed correctly; it is just an interval around the wrong quantity.

That is why `PromotionGate` takes a `CalibrationReport` and, by default, fails the release
when the judge is not trustworthy: Cohen's $\kappa$ below 0.60, expected calibration error
above 0.12, or false-pass rate above 15%. This judge fails the last test. The
[calibration example](../examples.md) walks through its numbers slice by slice, including
the slice where it is lenient enough to wave through 27% of human failures.

## What statistics does not fix

A gate with intervals, sequential tests and a calibrated judge is still only as good as what
it is fed. It will not notice that the eval set has no tasks from the slice you just broke,
that ten "independent" tasks are really ten turns of one conversation, or that canary
traffic at 3 a.m. is not traffic at noon. The [Statistics](../statistics.md) page lists
each method's assumptions; most real gate failures are one of those assumptions being
broken, not the arithmetic.

What statistics does give you is a decision rule that says "I don't know yet" when that is
the truth, and a number for how much more data would change its mind. That is the whole
idea behind celesta: separate scoring from deciding
([ADR 0001](../adr/0001-separate-scoring-from-deciding.md)), and make the deciding part
defensible.

To try it without installing anything, paste two columns of scores into the
[ship-gate playground](https://github.com/svdesilva/celesta/tree/main/playground). To use
it in code, start from the end-to-end example in [Examples](../examples.md).
