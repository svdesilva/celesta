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

## When is a judge trustworthy?

`is_trustworthy` is true only when all three hold (defaults in brackets):

- Cohen's kappa ≥ `min_kappa` (0.60)
- ECE ≤ `max_ece` (0.12)
- false-pass rate ≤ `max_false_pass_rate` (0.15)

Warnings are also raised for fewer than 20 pairs, a mean bias beyond ±0.10, and any
slice of 5 or more pairs whose kappa is below `min_kappa`. These do not change
`is_trustworthy` on their own.

## Reference

::: celesta.calibration
    options:
      members_order: source
      show_root_heading: false
