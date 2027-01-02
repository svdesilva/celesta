# Statistics behind the gate

celesta makes three statistical claims when it gates a release: the candidate is not worse
than the baseline (paired bootstrap), a canary stream is good enough to keep going (Wald's
SPRT), and the automated judge's confidence means what it says (ECE). This page gives the
formulas each one uses, exactly as `celesta.gates` and `celesta.calibration` implement them,
plus the assumptions you are buying into and where each method misleads.

Every Python block on this page runs in CI against the installed package, so the numbers
below cannot drift from the code.

## Notation

| Symbol | Meaning |
|---|---|
| $n$ | number of evaluation tasks (bootstrap) or canary observations so far (SPRT) |
| $s_{\text{base},i},\ s_{\text{cand},i}$ | baseline and candidate score on task $i$ |
| $\alpha$ | tolerated false-positive rate (Type I error) |
| $\beta$ | tolerated false-negative rate (Type II error, SPRT only) |
| $\delta$ | non-inferiority margin, `GateThresholds.max_regression` |
| $\tau$ | pass threshold on a $[0, 1]$ score, `JudgeCalibrator.pass_threshold` |

## 1. Paired bootstrap confidence interval

**Question answered:** how much better or worse is the candidate than the baseline, and how
sure are we?

`bootstrap_compare` works on per-task score differences when both runs scored the same
number of tasks (it assumes position $i$ is the same task in both lists):

$$
d_i = s_{\text{cand},i} - s_{\text{base},i}, \qquad
\hat\Delta = \bar d = \frac{1}{n}\sum_{i=1}^{n} d_i .
$$

It then draws $R$ resamples (`n_resamples`, default 2000). Resample $r$ picks $n$ indices
uniformly **with replacement** and records the mean of those differences:

$$
\hat\Delta^{*}_r = \frac{1}{n}\sum_{j=1}^{n} d_{I_{r,j}}, \qquad I_{r,j} \sim \text{Uniform}\{1,\dots,n\}.
$$

The $(1-\alpha)$ interval is the **percentile interval** of those resampled means:

$$
\text{CI}_{1-\alpha} = \left[\, q_{\alpha/2}\big(\hat\Delta^{*}\big),\ q_{1-\alpha/2}\big(\hat\Delta^{*}\big) \right].
$$

Pairing matters. Task difficulty usually varies far more than the change you are trying to
measure; differencing per task cancels that shared difficulty, so
$\operatorname{Var}(\bar d) = \operatorname{Var}(\bar s_\text{cand}) + \operatorname{Var}(\bar s_\text{base}) - 2\operatorname{Cov}$
is much smaller than the unpaired variance whenever the two runs are positively correlated.
When the lengths differ, celesta falls back to resampling each run independently and
differencing the means, which gives a wider interval.

### How the gate uses it

`PromotionGate` calls `bootstrap_compare(..., margin=max_regression)` with $\alpha = 0.05$ and
passes the `statistical_non_regression` check when

$$
q_{\alpha/2}\big(\hat\Delta^{*}\big) \ge -\delta \quad\text{and}\quad \hat\Delta \ge \texttt{min\_lift}.
$$

This is a **non-inferiority** test: the candidate may be slightly worse, but the plausible
range must not include a regression larger than $\delta$. Because only the lower end of a
two-sided 95% interval is checked, the effective one-sided error rate is $\alpha/2 = 2.5\%$.
If the whole interval is below zero ($q_{1-\alpha/2} < 0$), the regression is treated as
severe and a failed gate becomes `ROLLBACK` rather than `HOLD`.

`BootstrapResult.p_value_non_inferior` is the fraction of resampled means below
$-\delta$, i.e. $\frac{1}{R}\sum_r \mathbf{1}[\hat\Delta^{*}_r < -\delta]$. It is a bootstrap
tail estimate, useful for ranking how close a call was, not an exact p-value.

### Equivalence (TOST)

A change that should be quality-neutral (a cheaper model, a prompt refactor) makes a
two-sided claim: $|\Delta| < \delta_e$ for an equivalence margin $\delta_e$
(`GateThresholds.equivalence_margin`). `equivalence_test` runs Schuirmann's two one-sided
tests on the same resamples, $H_{01}: \Delta \le -\delta_e$ and $H_{02}: \Delta \ge +\delta_e$,
each at level $\alpha$, with bootstrap tail p-values

$$
p_{\text{lower}} = \frac{1}{R}\sum_r \mathbf{1}[\hat\Delta^{*}_r \le -\delta_e], \qquad
p_{\text{upper}} = \frac{1}{R}\sum_r \mathbf{1}[\hat\Delta^{*}_r \ge +\delta_e], \qquad
p_{\text{TOST}} = \max(p_{\text{lower}}, p_{\text{upper}}).
$$

Rejecting both is the same as the $(1 - 2\alpha)$ percentile interval lying inside
$(-\delta_e, +\delta_e)$, so the `equivalence` check passes when

$$
-\delta_e < q_{\alpha}\big(\hat\Delta^{*}\big) \quad\text{and}\quad q_{1-\alpha}\big(\hat\Delta^{*}\big) < \delta_e ,
$$

a 90% interval at the default $\alpha = 0.05$. The interval is narrower than the 95%
non-inferiority interval because each one-sided test spends the full $\alpha$ on its own
tail. Equivalence is never shown by a lack of evidence: a wide interval from a small eval set
fails the check, and so does an improvement larger than the margin.

```python
import numpy as np

from celesta.gates import bootstrap_compare

rng = np.random.default_rng(7)
difficulty = rng.uniform(0.4, 0.9, size=60)  # shared per-task difficulty
baseline = np.clip(difficulty + rng.normal(0, 0.03, 60), 0, 1)
candidate = np.clip(difficulty + 0.02 + rng.normal(0, 0.03, 60), 0, 1)

paired = bootstrap_compare(baseline.tolist(), candidate.tolist(), margin=0.02)
unpaired = bootstrap_compare(baseline.tolist(), candidate[:-1].tolist(), margin=0.02)

assert paired.paired and not unpaired.paired
assert paired.ci_low < paired.mean_delta < paired.ci_high
# Pairing cancels task difficulty, so the interval is much narrower.
assert (paired.ci_high - paired.ci_low) < 0.5 * (unpaired.ci_high - unpaired.ci_low)
assert paired.ci_low >= -0.02  # non-inferior within a 2-point margin
```

### Assumptions and caveats

- **Tasks are exchangeable draws** from the population you care about. Resampling cannot fix
  an evaluation set that misses a slice; it only quantifies noise within the set you have.
- **Position $i$ must be the same task in both runs.** Equal-length lists that are ordered
  differently are paired anyway, and the interval is then meaningless.
- **Small $n$ undercovers.** The percentile interval is typically too narrow below roughly 30
  tasks; widen the margin or collect more tasks rather than trusting a tight interval.
- **Clustered tasks** (several prompts from one conversation or document) are not independent.
  Resampling individual rows then understates the variance; aggregate per cluster first.
- Results are deterministic for a given `seed` (default 42), so the same inputs always give
  the same verdict.

## 2. Wald's sequential probability ratio test (SPRT)

**Question answered:** while a canary is running, is its pass rate good enough to promote,
bad enough to stop, or not yet clear?

`SPRTTest` treats each canary outcome $x_k \in \{0, 1\}$ as a Bernoulli draw with unknown pass
rate $p$ and tests two simple hypotheses:

$$
H_0 : p = p_0 \ (\text{not good enough}) \qquad\text{vs.}\qquad H_1 : p = p_1 \ (\text{good enough}), \quad p_0 < p_1 .
$$

After $n$ observations with $S_n = \sum_k x_k$ passes, the log-likelihood ratio is

$$
\Lambda_n = \sum_{k=1}^{n} \ln\frac{P(x_k \mid p_1)}{P(x_k \mid p_0)}
= S_n \ln\frac{p_1}{p_0} + (n - S_n)\ln\frac{1-p_1}{1-p_0}.
$$

Each pass adds $\ln(p_1/p_0) > 0$ and each failure adds $\ln\frac{1-p_1}{1-p_0} < 0$. The test
stops at the first $n$ where $\Lambda_n$ leaves the interval $(B, A)$, with Wald's boundaries

$$
A = \ln\frac{1-\beta}{\alpha}, \qquad B = \ln\frac{\beta}{1-\alpha}.
$$

| Condition | `SPRTResult.status` | Meaning |
|---|---|---|
| $\Lambda_n \ge A$ | `promote` | accept $H_1$: the pass rate is at least $p_1$-like |
| $\Lambda_n \le B$ | `reject` | accept $H_0$: the pass rate is at most $p_0$-like |
| otherwise, stream exhausted | `continue` | not enough evidence yet; keep sampling |

### Error rates and expected sample size

Wald's boundaries are approximations that ignore overshoot past the boundary. They guarantee
the realised error rates $\alpha'$, $\beta'$ satisfy

$$
\alpha' \le \frac{\alpha}{1-\beta}, \qquad \beta' \le \frac{\beta}{1-\alpha}, \qquad \alpha' + \beta' \le \alpha + \beta,
$$

so in practice the test is slightly conservative. The expected number of observations under
each hypothesis is approximately

$$
\mathbb{E}_{0}[N] \approx \frac{(1-\alpha)B + \alpha A}{\mu_0}, \qquad
\mathbb{E}_{1}[N] \approx \frac{\beta B + (1-\beta)A}{\mu_1},
$$

where $\mu_j = p_j \ln\frac{p_1}{p_0} + (1-p_j)\ln\frac{1-p_1}{1-p_0}$ is the mean step under
$H_j$. Overshoot makes real stopping times somewhat longer than this; the
[benchmarks](benchmarks.md) measure them directly.

With the defaults ($p_0 = 0.75$, $p_1 = 0.88$, $\alpha = 0.05$, $\beta = 0.10$):

```python
import math

from celesta.gates import SPRTTest

sprt = SPRTTest()  # p0=0.75, p1=0.88, alpha=0.05, beta=0.10
step_pass = math.log(0.88 / 0.75)  # +0.160
step_fail = math.log(0.12 / 0.25)  # -0.734
assert math.isclose(sprt.upper_bound, math.log(0.90 / 0.05))  # A = 2.890
assert math.isclose(sprt.lower_bound, math.log(0.10 / 0.95))  # B = -2.251

# A clean run needs ceil(A / step_pass) = 19 straight passes to promote ...
assert math.ceil(sprt.upper_bound / step_pass) == 19
assert sprt.evaluate([True] * 18).status == "continue"
assert sprt.evaluate([True] * 19).status == "promote"
# ... but 4 straight failures are enough to reject: failures carry more evidence.
assert sprt.evaluate([False] * 3).status == "continue"
assert sprt.evaluate([False] * 4).status == "reject"

# Wald's approximate expected sample size when the canary is exactly at p0.
mu0 = 0.75 * step_pass + 0.25 * step_fail
asn0 = (0.95 * sprt.lower_bound + 0.05 * sprt.upper_bound) / mu0
assert 30 < asn0 < 33  # about 31 observations, versus a fixed 200-sample run
```

### Assumptions and caveats

- **Independent, identically distributed outcomes.** Traffic that drifts during the canary
  (time of day, a new customer cohort) breaks the i.i.d. assumption the error bounds rely on.
- **Rates between $p_0$ and $p_1$ are an indifference zone.** If the true rate sits there,
  either decision is acceptable by construction, and the test can take a long time to stop.
  Narrowing the gap $p_1 - p_0$ buys precision at the cost of many more samples.
- **`continue` is not a pass.** `evaluate` stops reading at the first boundary crossing, and if
  the stream ends first it returns `continue`. celesta does not truncate the test for you;
  decide up front what you do when the canary budget runs out.
- **Do not restart the test on the same data.** Re-running `evaluate` on a growing stream is
  fine (it replays from the start); discarding early failures and starting over is not.

## 3. Expected calibration error (ECE)

**Question answered:** when the judge says it is 80% sure a response passes, do humans pass
about 80% of those responses?

`JudgeCalibrator` binarises the human label at the pass threshold and takes the judge's
confidence from `judge_confidence`, falling back to `judge_score` when no confidence is given:

$$
y_i = \mathbf{1}[h_i \ge \tau], \qquad c_i = \operatorname{clip}\big(\text{judge\_confidence}_i \text{ or } \text{judge\_score}_i,\ 0,\ 1\big).
$$

The interval $[0, 1]$ is split into $M$ equal-width bins (`n_bins`, default 10; the last bin
includes 1.0). For each non-empty bin $B_b$:

$$
\text{conf}(B_b) = \frac{1}{|B_b|}\sum_{i \in B_b} c_i, \qquad
\text{acc}(B_b) = \frac{1}{|B_b|}\sum_{i \in B_b} y_i,
$$

and ECE is the sample-weighted mean gap between them:

$$
\text{ECE} = \sum_{b=1}^{M} \frac{|B_b|}{N}\,\big|\text{acc}(B_b) - \text{conf}(B_b)\big|.
$$

Here "accuracy" is the **human pass rate** in the bin, so $c_i$ is read as the judge's
probability that a human would pass sample $i$. Each `ReliabilityBin` in the report holds one
$(\text{conf}, \text{acc}, |B_b|)$ triple; plotting them against the diagonal gives the
reliability diagram.

```python
from celesta.calibration import CalibrationPair, JudgeCalibrator

# 10 samples at confidence 0.9 (8 pass for humans) and 10 at 0.3 (1 passes).
pairs = [
    CalibrationPair(
        sample_id=f"hi{i}", human_score=1.0 if i < 8 else 0.0, judge_score=0.9, judge_confidence=0.9
    )
    for i in range(10)
] + [
    CalibrationPair(
        sample_id=f"lo{i}", human_score=1.0 if i < 1 else 0.0, judge_score=0.3, judge_confidence=0.3
    )
    for i in range(10)
]
report = JudgeCalibrator(pass_threshold=0.75).evaluate(pairs)

# ECE = 10/20 * |0.8 - 0.9| + 10/20 * |0.1 - 0.3| = 0.05 + 0.10 = 0.15
assert abs(report.ece - 0.15) < 1e-9
filled = [b for b in report.reliability_bins if b.count]
assert [(b.avg_confidence, b.empirical_accuracy) for b in filled] == [(0.3, 0.1), (0.9, 0.8)]
```

### How the calibrator uses it

A judge is `is_trustworthy` only if all three hold: Cohen's $\kappa \ge$ `min_kappa` (0.60),
$\text{ECE} \le$ `max_ece` (0.12) and false-pass rate $\le$ `max_false_pass_rate` (0.15).
ECE alone is not enough: a judge that always outputs the base rate has ECE near zero and no
ability to tell good responses from bad ones, which $\kappa$ catches. For reference,

$$
\kappa = \frac{p_o - p_e}{1 - p_e}, \qquad p_e = \bar y\,\bar{\hat y} + (1-\bar y)(1-\bar{\hat y}),
$$

where $p_o$ is raw pass/fail agreement and $\hat y_i = \mathbf{1}[\text{judge\_score}_i \ge \tau]$.

### Assumptions and caveats

- **Binning changes the number.** Different `n_bins` give different ECE on the same data;
  compare ECE values only at the same bin count.
- **ECE is biased upward on small samples.** Even a perfectly calibrated judge shows a
  positive ECE from sampling noise in sparse bins. Below a few hundred labelled pairs, read
  the reliability bins (and their counts) rather than the single number, and put a bootstrap
  interval on it with `JudgeCalibrator(n_bootstrap=500)` (the interval inherits the upward
  bias, so it can sit above the point estimate on a small set).
- **Gaps of opposite sign do not cancel.** Over-confidence in one bin and under-confidence in
  another both add to ECE; the reliability diagram shows which direction the judge is off.
- **Without `judge_confidence`, ECE measures the score as a probability.** That is only
  meaningful if the judge's score was meant to be one.

## Further reading

- B. Efron and R. Tibshirani, *An Introduction to the Bootstrap*, Chapman & Hall, 1993.
- A. Wald, "Sequential Tests of Statistical Hypotheses", *Annals of Mathematical Statistics*
  16(2), 1945.
- M. P. Naeini, G. Cooper and M. Hauskrecht, "Obtaining Well Calibrated Probabilities Using
  Bayesian Binning", *AAAI*, 2015.
- C. Guo, G. Pleiss, Y. Sun and K. Q. Weinberger, "On Calibration of Modern Neural Networks",
  *ICML*, 2017.
