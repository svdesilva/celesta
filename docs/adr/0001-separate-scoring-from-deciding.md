# ADR 0001: Separate scoring from deciding

- **Status:** Accepted
- **Date:** 2026-12-06
- **Deciders:** Sandesh de Silva

## Context

An evaluation pipeline for an AI system answers two different questions:

1. **Scoring:** how good is *this output* on *this task*? The answer is a per-sample
   measurement: a number, a pass/fail flag, a rationale.
2. **Deciding:** given many such measurements for a baseline and a candidate, plus
   policy, cost, latency and judge-reliability evidence, should the candidate *ship*?
   The answer is a release verdict with its uncertainty and the evidence behind it.

Ad-hoc eval scripts usually fuse the two: a script averages judge scores, compares the
average to a hard-coded threshold and prints "PASS". That fusion causes the failures
`celesta` exists to prevent:

- **Noise is invisible.** A point average hides sample size and variance, so a 0.01 lift
  on 30 noisy samples looks the same as one on 3,000.
- **Judge error leaks into the verdict.** If the judge is poorly calibrated against human
  labels, the threshold is applied to the wrong quantity, and nothing in the script says so.
- **Thresholds get tuned into scorers.** Release policy ("we tolerate at most a 2-point
  regression") ends up encoded inside individual criteria, where it is hard to audit and
  impossible to change without re-scoring.
- **Non-quality evidence has nowhere to go.** Policy denials, cost and latency budgets are
  bolted on as extra `if` statements rather than combined in one place.

## Decision

`celesta` keeps scoring and deciding in separate layers with a narrow, typed interface
between them.

**Scoring layer** (`celesta.rubrics`, `celesta.calibration`, `celesta.policies`,
`celesta.traces`) produces *evidence* and never a release verdict:

- `Rubric.evaluate` turns one `EvalSample` into one `EvalResult`: a weighted
  `overall_score`, a per-sample `passed` flag, `veto_triggered`, and per-criterion results
  with rationales. A rubric's `pass_threshold` describes what an acceptable *sample* looks
  like; it says nothing about whether a *release* is acceptable.
- `JudgeCalibrator.evaluate` measures how far the judge can be trusted (Cohen's kappa,
  Spearman rho, ECE, false-pass rate) and reports `is_trustworthy`.
- `PolicyEngine.evaluate_trace` reports guardrail outcomes per trace.

**Deciding layer** (`celesta.gates`) consumes that evidence and owns every release
threshold:

- `PromotionGate.evaluate` takes sequences of `EvalResult` for baseline and candidate,
  optional `PolicyReport`s, an optional `CalibrationReport`, and latency and cost samples.
- All release policy lives in `GateThresholds` (`max_regression`, `min_pass_rate`,
  `max_veto_rate`, `require_calibrated_judge`, budgets). Statistical machinery
  (`bootstrap_compare`, `SPRTTest`, `pareto_frontier`) operates on score sequences, not on
  rubrics.
- The output is a `GateDecision`: a `SHIP` / `HOLD` / `ROLLBACK` verdict, one `GateCheck`
  per piece of evidence, the bootstrap interval, and a Markdown decision memo.

The dependency points one way: `gates` imports the result types of the scoring modules;
no scoring module imports `gates`.

```mermaid
flowchart LR
    subgraph Scoring["Scoring: per-sample evidence"]
        R[rubrics<br/>EvalResult]
        C[calibration<br/>CalibrationReport]
        P[policies<br/>PolicyReport]
    end
    subgraph Deciding["Deciding: release verdict"]
        G[gates<br/>GateThresholds → GateDecision]
    end
    R --> G
    C --> G
    P --> G
    G --> M[Decision memo<br/>SHIP / HOLD / ROLLBACK]
```

## Consequences

**Positive**

- *Re-decide without re-scoring.* Changing `GateThresholds` (say, tightening
  `max_regression` for a high-risk launch) reuses the same `EvalResult`s. Scoring, often the
  expensive LLM-judge step, runs once.
- *Uncertainty is first-class.* Because the gate sees every per-sample score, it can
  compute paired bootstrap intervals and SPRT boundaries rather than comparing a point
  average to a constant.
- *Judge trust is an explicit check.* A poorly calibrated judge shows up as a failing
  `judge_calibration` check in the memo instead of silently skewing the verdict.
- *Auditability.* Every verdict comes with the checks and numbers that produced it, and
  release policy is a single reviewable object.
- *Independent testing.* Scorers are tested against fixed samples; gates are tested
  against synthetic `EvalResult` sequences with known statistics.

**Negative / accepted costs**

- *Two thresholds that look alike.* `Rubric.pass_threshold` (per sample) and
  `GateThresholds.min_pass_rate` (per release) are both "pass" settings. The docs must keep
  explaining the difference.
- *More plumbing for the simple case.* A user who only wants "average score ≥ 0.8" still
  builds `EvalResult`s and calls `PromotionGate`. The quickstart absorbs this.
- *A stable interface to maintain.* `EvalResult`, `CalibrationReport` and `PolicyReport`
  are a contract between layers; changing them is a breaking change for the gate and for
  anyone feeding results from their own scorers.

## Alternatives considered

- **Scorers return verdicts directly.** Each rubric would emit SHIP/HOLD. Rejected: a
  single rubric cannot see the baseline, calibration, policy or budgets, and per-rubric
  verdicts have no principled way to combine.
- **One monolithic `Evaluator` class.** Score and decide in one call. Rejected: it couples
  expensive scoring to cheap deciding, makes re-deciding cost a full re-score, and hides
  release policy inside an object with many other responsibilities.
- **Bake statistics into the rubric.** Have `Rubric` compute confidence intervals over a
  batch. Rejected: intervals for a *comparison* need both arms paired by sample, which is
  the gate's job, not a single rubric's.
