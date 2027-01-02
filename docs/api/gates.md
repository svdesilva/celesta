# `celesta.gates`

The statistics that turn evaluation results into a release decision:

- `bootstrap_compare`: confidence interval for the candidate-minus-baseline quality delta
  (paired when both lists are the same length).
- `equivalence_test`: two one-sided tests (TOST) on the same resamples, for changes that
  should leave quality unchanged within a margin.
- `SPRTTest`: Wald's sequential test on a stream of pass/fail outcomes, for canaries that
  should stop as soon as the evidence is clear.
- `pareto_frontier`: which configurations are not beaten on quality, p95 latency and cost
  at once.
- `PromotionGate`: runs the checks below and returns a `GateDecision` with a verdict of
  `SHIP`, `HOLD` or `ROLLBACK` and a Markdown decision memo.

## Usage

```python
import numpy as np

from celesta import (
    EvalResult,
    GateThresholds,
    ModelCandidate,
    PromotionGate,
    SPRTTest,
    bootstrap_compare,
    pareto_frontier,
)

rng = np.random.default_rng(0)
baseline = np.clip(rng.normal(0.80, 0.10, 300), 0, 1)
candidate = np.clip(baseline + rng.normal(0.02, 0.05, 300), 0, 1)  # same 300 prompts

boot = bootstrap_compare(baseline.tolist(), candidate.tolist(), margin=0.02)
assert boot.paired and boot.ci_low < boot.mean_delta < boot.ci_high
print(f"delta {boot.mean_delta:+.3f}, 95% CI [{boot.ci_low:+.3f}, {boot.ci_high:+.3f}]")


def results(scores: np.ndarray) -> list[EvalResult]:
    return [
        EvalResult(
            sample_id=f"s{i}",
            rubric_name="ticket-summary",
            rubric_version="1.2.0",
            overall_score=float(s),
            passed=s >= 0.6,
            veto_triggered=False,
            confidence=1.0,
            criteria=[],
        )
        for i, s in enumerate(scores)
    ]


gate = PromotionGate(
    GateThresholds(min_pass_rate=0.85, max_regression=0.02, max_p95_latency_ms=2500)
)
decision = gate.evaluate(
    "summarizer-v2",
    results(baseline),
    results(candidate),
    candidate_latencies_ms=rng.normal(1400, 300, 300).tolist(),
)
assert decision.verdict == "SHIP", [c.detail for c in decision.checks if not c.passed]
memo = decision.to_markdown()
assert memo.startswith("# Launch Gate Decision Memo")

# Canary: stop as soon as the pass rate is clearly above p1 or below p0.
sprt = SPRTTest(p0=0.75, p1=0.88).evaluate(rng.uniform(size=500) < 0.93)
assert sprt.status == "promote" and sprt.n_samples < 500

frontier = pareto_frontier(
    [
        ModelCandidate(
            name="large", quality_score=0.91, p95_latency_ms=2400, cost_per_task_usd=0.020
        ),
        ModelCandidate(
            name="small", quality_score=0.86, p95_latency_ms=900, cost_per_task_usd=0.004
        ),
        ModelCandidate(
            name="legacy", quality_score=0.84, p95_latency_ms=1600, cost_per_task_usd=0.009
        ),
    ]
)
assert [p.candidate.name for p in frontier if p.is_pareto_optimal] == ["large", "small"]
```

## Gate checks

Every check is a blocker unless noted. Optional checks run only when their input is given.

| Check | Passes when | Input |
|---|---|---|
| `statistical_non_regression` | bootstrap `ci_low ≥ -max_regression` and `mean_delta ≥ min_lift` | always |
| `equivalence` | the 90% bootstrap CI of the delta lies within `±equivalence_margin` (TOST) | `equivalence_margin` set |
| `rubric_pass_rate` | candidate pass rate ≥ `min_pass_rate`; the judge-corrected rate if `correct_pass_rate_for_judge=True` and `calibration` is given | always |
| `sample_size` | sample count ≥ the count needed for `min_power` against `max_regression`; a warning unless `require_adequate_sample=True` | `min_power` set and `max_regression > 0` |
| `segment_non_regression` | no segment has a Bonferroni-adjusted CI entirely below 0 **and** a mean drop larger than `max_segment_regression` | `segments` |
| `hard_veto_rate` | candidate veto rate ≤ `max_veto_rate` | always |
| `policy_guardrails` | denied traces ≤ `max_policy_denies` | `policy_reports` |
| `judge_calibration` | `calibration.is_trustworthy` (a warning if `require_calibrated_judge=False`) | `calibration` |
| `p95_latency_budget` | p95 latency ≤ `max_p95_latency_ms` | `candidate_latencies_ms` and the threshold |
| `mean_cost_budget` | mean cost ≤ `max_mean_cost_usd` | `candidate_costs_usd` and the threshold |

The verdict is `SHIP` when no blocker fails. Otherwise it is `ROLLBACK` if the whole CI is
below zero or the veto rate exceeds `max(0.05, max_veto_rate)`, and `HOLD` if not.

## Equivalence: changes that should not move quality

Non-regression asks "is the candidate no worse?", which is the right question for a change
meant to improve quality. A model swap to cut cost, a prompt refactor or a provider
migration makes a different claim: quality is unchanged. For those, set
`equivalence_margin` and the gate adds an `equivalence` check, two one-sided tests
(TOST) on the paired bootstrap:

```python
import numpy as np

from celesta import EvalResult, GateThresholds, PromotionGate, equivalence_test

rng = np.random.default_rng(0)
baseline = rng.uniform(0.6, 0.9, 300)
candidate = np.clip(baseline + rng.normal(0.0, 0.05, 300), 0, 1)  # same quality, cheaper

tost = equivalence_test(baseline.tolist(), candidate.tolist(), margin=0.02)
assert tost.equivalent and -0.02 < tost.ci_low and tost.ci_high < 0.02
assert tost.p_value <= 0.05


def results(scores: np.ndarray) -> list[EvalResult]:
    return [
        EvalResult(
            sample_id=f"s{i}",
            rubric_name="r",
            rubric_version="1",
            overall_score=float(s),
            passed=s >= 0.6,
            veto_triggered=False,
            confidence=1.0,
            criteria=[],
        )
        for i, s in enumerate(scores)
    ]


gate = PromotionGate(GateThresholds(min_pass_rate=0.5, equivalence_margin=0.02))
decision = gate.evaluate("small-model-swap", results(baseline), results(candidate))
assert decision.verdict == "SHIP"
assert decision.equivalence is not None and decision.equivalence.equivalent
```

How it decides:

- The null hypotheses are `delta <= -margin` and `delta >= +margin`, each tested at
  `alpha = 0.05` on the bootstrap distribution of the delta (the same resamples as
  `statistical_non_regression`). Both are rejected when the `1 - 2 * alpha = 90%`
  percentile interval lies strictly inside `(-margin, +margin)`.
- `EquivalenceResult.p_value` is the larger of the two one-sided bootstrap tail fractions,
  the TOST p-value; `ci_low` and `ci_high` are the 90% interval the memo shows.
- The check is a blocker and runs alongside `statistical_non_regression`, so a candidate
  that is *better* by more than the margin fails `equivalence` and holds the release: for a
  change that claims to be neutral, a large gain is as much a surprise as a loss (a leaked
  answer key, a judge drift, a changed eval set). Widen the margin, or drop the key, when
  improvement is the goal.
- A small or noisy eval set gives a wide interval and fails the check; equivalence cannot be
  shown by lack of evidence. `sample_size` reports how many samples the margin needs.

From the CLI, add `equivalence_margin` under `thresholds` in `celesta.yml`.

## Per-segment checks

An overall improvement can hide a segment that got much worse: English up 3 points, Spanish
down 10. Pass `segments`, a mapping from `sample_id` to a segment name, and the gate compares
each segment on its own:

```python
import numpy as np

from celesta import EvalResult, PromotionGate

rng = np.random.default_rng(0)


def result(sample_id: str, score: float) -> EvalResult:
    return EvalResult(
        sample_id=sample_id,
        rubric_name="r",
        rubric_version="1",
        overall_score=score,
        passed=True,
        veto_triggered=False,
        confidence=1.0,
        criteria=[],
    )


baseline, candidate, segments = [], [], {}
for lang, n, delta in [("en", 400, 0.03), ("es", 60, -0.10)]:
    for i in range(n):
        sid = f"{lang}-{i}"
        score = float(rng.uniform(0.7, 0.9))
        baseline.append(result(sid, score))
        candidate.append(result(sid, score + delta + float(rng.normal(0, 0.03))))
        segments[sid] = lang

decision = PromotionGate().evaluate("multilingual-v2", baseline, candidate, segments=segments)
assert decision.verdict == "HOLD"
assert [s.segment for s in decision.segments if s.regressed] == ["es"]
```

How it decides:

- Samples are paired by `sample_id`; ones missing from either run are left out.
- Segments with fewer than `min_segment_size` paired samples are listed as too small and
  not judged.
- Each judged segment gets a paired bootstrap CI at `alpha / k` for `k` judged segments
  (Bonferroni), so checking ten segments doesn't give ten chances of a false alarm.
- A segment **regressed** when its whole adjusted CI is below zero *and* its mean drop is
  larger than `max_segment_regression`: a real drop that also matters. A noisy dip whose CI
  still includes zero, or a small but certain drop, doesn't hold the release.

The memo adds a Segments table, and `GateDecision.segments` holds a `SegmentResult` per
segment. From the CLI, add a `segment` field to the result rows.

## Is the eval set big enough?

With few samples the bootstrap CI is wide, so an equally good candidate can fail
`statistical_non_regression` by chance. The `sample_size` check says when that's the likely
reason. If the candidate is as good as the baseline, the non-regression check passes with
probability `min_power` once

$$
n \ge \left(\frac{(z_{1-\alpha/2} + z_{\text{power}})\,\sigma_\Delta}{\text{max\_regression}}\right)^2
$$

where $\sigma_\Delta$ is the standard deviation of the per-sample score delta (paired), or
$\sqrt{\sigma_b^2 + \sigma_c^2}$ for unpaired runs, which then compare the smaller arm. The
check also reports the smallest margin the current set supports. Plan an eval set ahead of
time with `PromotionGate.required_sample_size(delta_std, margin)`:

```python
from celesta import PromotionGate

# Score deltas vary by about 0.1; we want to catch a 2-point drop.
assert PromotionGate.required_sample_size(0.1, 0.02) == 197
```

By default a failing `sample_size` check is a warning, so the verdict doesn't change. Set
`require_adequate_sample=True` to HOLD underpowered decisions.

### How sensitivity scales with the eval set

The same approximation gives the whole curve. At $n$ samples the smallest regression the
check detects with the target power is $(z_{1-\alpha/2} + z_{\text{power}})\,\sigma_\Delta / \sqrt{n}$,
and an equally good candidate passes the check against `max_regression` with probability

$$
\Phi\!\left(\frac{\text{max\_regression}\,\sqrt{n}}{\sigma_\Delta} - z_{1-\alpha/2}\right).
$$

`PromotionGate.power_curve` tabulates both over a ladder of sample sizes, always including
the required size and, when given, the current one:

```python
from celesta import PromotionGate

curve = PromotionGate.power_curve(0.1, 0.02, current_sample_size=60)
here = next(p for p in curve.points if p.current)
assert 0.3 < here.power < 0.4  # 60 samples pass an equally good candidate only ~1/3 of the time
assert curve.required_sample_size == 197
assert abs(next(p for p in curve.points if p.required).power - 0.8) < 0.01  # 197 is rounded up
assert next(p for p in curve.points if p.sample_size == 400).detectable_margin < 0.015
print(curve.to_markdown())
```

Every decision that runs the `sample_size` check carries the curve for its own
`delta_std`, margin and power in `GateDecision.power_curve`, and the memo prints it as a
Power Curve table with the current and required rows marked. Read it as: "to detect a
1-point drop instead of a 2-point one, we need the 800-sample row." The curve is as
approximate as the sample-size formula: a normal approximation with the observed
$\sigma_\Delta$ treated as known, so treat it as a planning aid, not a guarantee.

## Judge-corrected pass rate

An LLM judge that wrongly passes 20% of bad outputs inflates the pass rate it reports. When
you pass a `calibration` report, the gate also estimates the true pass rate from the judge's
measured error rates (the Rogan-Gladen estimator,
`CalibrationReport.correct_pass_rate`):

$$
\hat{p}_{\text{true}} = \frac{p_{\text{obs}} - \text{FPR}}{(1 - \text{FNR}) + (1 - \text{FPR}) - 1}
$$

where FPR is the judge's false-pass rate and FNR its false-fail rate, clipped to [0, 1]. The
result appears in the memo and in `GateDecision.judge_corrected_pass_rate`. With
`GateThresholds(correct_pass_rate_for_judge=True)` the `rubric_pass_rate` check uses it
instead of the observed rate, and fails closed if the judge is no better than chance
(`(1 - FNR) + (1 - FPR) <= 1`).

The correction treats the error rates as exact. With a small calibration set they are
noisy, so the corrected rate is too; label more pairs before relying on it for a close call.

## Reference

::: celesta.gates
    options:
      members_order: source
      show_root_heading: false
