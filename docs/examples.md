# Examples

Run the end-to-end release gate workflow:

```bash
python examples/end_to_end_ship_gate.py
```

The example demonstrates:

1. Constructing agent `TraceGraph` spans with parallel retrieval, SQL tool calls, and LLM synthesis.
2. Enforcing a `PolicySet` with per-trace budgets and SQL guardrails.
3. Grading with a versioned `Rubric` combining deterministic checks, trace loop vetoes, and `LLMJudgeScorer`.
   The mock judge is seeded but noisy (each prompt gets its own score around a mean), so
   per-sample quality varies the way it does with a real judge.
4. Validating judge trustworthiness via `JudgeCalibrator`.
5. Running `PromotionGate`, `SPRTTest`, and `pareto_frontier` to emit an executive Decision Memo.

!!! note "Why the example uses noisy scores"
    A paired bootstrap resamples the per-sample differences `candidate - baseline`. If every
    sample has the same score, every difference is identical and the confidence interval has
    zero width, which overstates certainty. Use realistic, varying per-sample scores (or real
    judge output) when trying the gate on your own data.

## Judge calibration on the noisy benchmark set

Before letting an automated judge gate a release, check it against human labels. This
example runs `JudgeCalibrator` on the public
[`noisy_judge_v1`](benchmarks.md#3-public-noisy-judge-vs-human-dataset-noisy_judge_v1) set
(240 synthetic rows, 4 slices) and reports every headline number with a row-level bootstrap
95% confidence interval:

```bash
python examples/calibration_noisy_judge.py
# optional reliability diagram PNG (needs the plots extra: pip install "celesta[plots]")
python examples/calibration_noisy_judge.py --plot reliability.png
```

Output (default seed, 500 bootstrap resamples):

| Metric | Estimate | 95% CI |
|---|---:|---:|
| Raw agreement | 0.879 | [0.838, 0.917] |
| Cohen's kappa | 0.661 | [0.535, 0.763] |
| ECE (10 bins) | 0.105 | [0.090, 0.146] |
| False-pass rate | 0.212 | [0.107, 0.316] |
| False-fail rate | 0.096 | [0.057, 0.143] |

| Slice | n | Kappa | False-pass | False-fail |
|---|---:|---:|---:|---:|
| `refusal` | 60 | 0.667 | 20.0% | 8.0% |
| `retrieval_qa` | 60 | 0.646 | 25.0% | 8.3% |
| `summarization` | 60 | 0.595 | 0.0% | 15.4% |
| `tool_use` | 60 | 0.701 | 27.3% | 5.3% |

![Reliability diagram for noisy_judge_v1](assets/noisy_judge_reliability.png)

What the numbers say, without rounding them up:

- **The judge is not trustworthy for gating.** Its false-pass rate (21.2%) is above the
  15% limit: about one in five responses that humans failed would be waved through.
- **Kappa passes, but only just.** 0.661 is above the 0.60 bar, yet the interval
  [0.535, 0.763] crosses it. On 240 rows you cannot claim the judge clears the bar.
- **ECE passes on the point estimate only.** 0.105 is under the 0.12 limit; the upper end
  of its interval (0.146) is not.
- **Slices disagree with the headline.** `tool_use`, where the judge is lenient, has the
  most false passes (27.3%). `summarization`, where it is harsh, has no false passes but
  the most false fails, and its kappa (0.595) is below the bar.
- **For context, people disagree too.** Pairwise kappa between the three simulated
  annotators is 0.50–0.63. The judge is scored against their majority vote, which is less
  noisy than any one of them.
- **The reliability curve sits above the diagonal.** The judge was built to be
  overconfident about the hidden true label, but the majority vote passes more rows than
  the truth does (78% vs about 70%, partly because annotator `c` is lenient). Measured
  against humans, the judge therefore looks *under*confident above 0.6 confidence.
- **Ignore the "harshness bias" warning here.** Mean bias compares a continuous judge
  score with 0/1 human labels, so it is pulled negative by construction. Use the slice
  false-pass and false-fail rates instead.

All numbers come from a synthetic dataset and say nothing about any real model; see the
[datasheet](https://github.com/svdesilva/celesta/blob/main/benchmarks/data/DATASHEET.md).
