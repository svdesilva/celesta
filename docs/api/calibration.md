# `celesta.calibration`

Before an LLM judge is allowed to gate a release, check it against human labels.
`JudgeCalibrator` takes paired human and judge scores and reports agreement (raw and
Cohen's kappa on pass/fail), correlation (Pearson, Spearman), error (MAE, bias,
false-pass and false-fail rates) and calibration (ECE with a reliability diagram),
overall and per slice. `is_trustworthy` is the single flag `PromotionGate` uses.

## Usage

```python
import numpy as np

from celesta import CalibrationPair, JudgeCalibrator

# Synthetic labels: the judge tracks the human score with noise, and is
# noisier on the "long_ticket" slice.
rng = np.random.default_rng(7)
pairs = []
for i in range(200):
    slice_name = "long_ticket" if i % 4 == 0 else "short_ticket"
    human = float(rng.uniform())
    noise = 0.25 if slice_name == "long_ticket" else 0.08
    judge = float(np.clip(human + rng.normal(0.0, noise), 0.0, 1.0))
    pairs.append(
        CalibrationPair(
            sample_id=f"s{i}", human_score=human, judge_score=judge, slice_name=slice_name
        )
    )

report = JudgeCalibrator(pass_threshold=0.75, min_kappa=0.6).evaluate(pairs)

print(
    f"kappa={report.cohens_kappa:.3f}  ECE={report.ece:.3f}  "
    f"false_pass={report.false_pass_rate:.1%}  trustworthy={report.is_trustworthy}"
)
assert 0.0 < report.cohens_kappa < 1.0
assert len(report.reliability_bins) > 0
by_slice = {s.slice_name: s for s in report.slices}
assert by_slice["long_ticket"].cohens_kappa < by_slice["short_ticket"].cohens_kappa
for warning in report.warnings:
    print("warning:", warning)
```

Scores are binarised at `pass_threshold` for kappa and the error rates. ECE uses
`judge_confidence` when it is set and falls back to `judge_score` otherwise. Slices are
reported only when more than one `slice_name` is present.

## How sure is the verdict?

Kappa, ECE and the error rates are point estimates from however many pairs you labeled.
`n_bootstrap` adds a percentile bootstrap interval for each (pairs resampled with
replacement) and warns when a trust metric's interval contains its threshold, so a
borderline judge isn't trusted, or rejected, on a number that could land on either side:

```python
import numpy as np

from celesta import CalibrationPair, JudgeCalibrator

# A calibrated but middling judge: confidence p, human pass ~ Bernoulli(p).
rng = np.random.default_rng(0)
p = rng.beta(0.5, 0.5, 120)
pairs = [
    CalibrationPair(
        sample_id=f"s{i}",
        human_score=float(rng.uniform() < p[i]),
        judge_score=float(p[i]),
        judge_confidence=float(p[i]),
    )
    for i in range(120)
]

report = JudgeCalibrator(pass_threshold=0.5, n_bootstrap=300).evaluate(pairs)
kappa = report.interval("cohens_kappa")
assert kappa is not None
print(f"kappa={kappa.estimate:.3f}  95% CI [{kappa.ci_low:.3f}, {kappa.ci_high:.3f}]")
assert kappa.ci_low < 0.6 < kappa.ci_high  # the trust threshold is inside the interval
assert any("not settled" in w for w in report.warnings)
```

`CalibrationReport.intervals` holds a `MetricInterval` per metric (`cohens_kappa`, `ece`,
`false_pass_rate`, `false_fail_rate`), `report.interval(name)` looks one up, and
`celesta calibrate --bootstrap N` prints them. Intervals are deterministic for a `seed`
(default 42) and use `bootstrap_alpha` (default 0.05, a 95% interval). `is_trustworthy`
is still decided on the point estimates; the warning is what tells you to label more
pairs before relying on it.

ECE is biased upward by sampling noise, and resamples inherit that bias, so on a small
set its interval can sit above the point estimate. Read it as the range of ECE values a
labeled set of this size would produce, not as a symmetric error bar.

## When is a judge trustworthy?

`is_trustworthy` is true only when all three hold (defaults in brackets):

- Cohen's kappa ≥ `min_kappa` (0.60)
- ECE ≤ `max_ece` (0.12)
- false-pass rate ≤ `max_false_pass_rate` (0.15)

Warnings are also raised for fewer than 20 pairs, a mean bias beyond ±0.10, and any
slice of 5 or more pairs whose kappa is below `min_kappa`. These do not change
`is_trustworthy` on their own.

## Are the human labels themselves reliable?

Kappa measures the judge against `human_score`, so it inherits whatever noise is in those
labels: a judge compared with labels that two annotators would disagree on looks worse
than it is. When several people rated the same samples, `rater_agreement` measures how
much they agree before their consensus is used as the standard:

```python
import numpy as np

from celesta import CalibrationPair, JudgeCalibrator, rater_agreement

rng = np.random.default_rng(11)
ratings: dict[str, dict[str, float]] = {}
for i in range(150):
    truth = float(rng.uniform(0.2, 1.0))
    ratings[f"s{i}"] = {
        rater: float(np.clip(truth + rng.normal(0.0, 0.05), 0.0, 1.0))
        for rater in ("ann", "bo", "cy")
    }
ratings["s3"].pop("cy")  # raters may skip samples

agreement = rater_agreement(ratings, pass_threshold=0.75)
assert agreement.sample_count == 150 and agreement.rater_count == 3
assert agreement.alpha_nominal > 0.8 and agreement.reliable
assert agreement.fleiss_kappa is None  # one sample has two ratings, the rest three

# The same numbers land on the calibration report, with a warning if agreement is weak.
pairs = [
    CalibrationPair(
        sample_id=sid,
        human_score=float(np.mean(list(by_rater.values()))),
        judge_score=float(np.clip(np.mean(list(by_rater.values())) + rng.normal(0, 0.05), 0, 1)),
    )
    for sid, by_rater in ratings.items()
]
report = JudgeCalibrator(pass_threshold=0.75).evaluate(pairs, rater_scores=ratings)
assert report.rater_agreement is not None and report.rater_agreement.reliable
assert not any("Human raters" in w for w in report.warnings)
```

`RaterAgreement` carries, over the samples with at least two ratings:

- `alpha_nominal`: Krippendorff's alpha on the pass/fail labels (scores binarised at
  `pass_threshold`), and `alpha_interval`, the same statistic on the raw scores. Alpha is
  $1 - D_o / D_e$, the observed disagreement over the disagreement expected if the ratings
  were assigned at random, computed from the coincidence matrix of values paired within
  each sample. It handles any number of raters and missing ratings. For interval data
  the disagreement between two scores is their squared difference; for nominal data it
  is 0 or 1.
- `fleiss_kappa`: Fleiss' kappa on pass/fail, $(\bar P - \bar P_e) / (1 - \bar P_e)$ with
  $\bar P$ the mean per-sample pairwise agreement and $\bar P_e$ the agreement expected
  from the pooled label frequencies. It is defined only when every sample has the same
  number of ratings, and is `None` otherwise.
- `raw_agreement`: the share of rater pairs that agree on pass/fail, uncorrected for chance.
- `reliable`: `alpha_nominal >= min_alpha`. The default 0.667 is Krippendorff's floor for
  drawing tentative conclusions from coded data; 0.8 is his bar for relying on it.

Both implementations are checked against the worked examples in Krippendorff (2011)
(nominal 0.691, interval 0.811) and Fleiss (1971) (0.210) in `tests/test_rater_agreement.py`.

Pass the ratings to `JudgeCalibrator.evaluate(pairs, rater_scores=...)` and the report's
`rater_agreement` is filled in. When `alpha_nominal` is below `min_rater_alpha` (0.667)
the report warns that the judge's kappa is measured against noisy labels and is
attenuated by it; `is_trustworthy` is not changed, because weak labels say nothing about
the judge either way. Adjudicate the disagreements and re-run. From the command line,
`celesta calibrate pairs.json --raters ratings.json` prints the same figures.

## Reference

::: celesta.calibration
    options:
      members_order: source
      show_root_heading: false
