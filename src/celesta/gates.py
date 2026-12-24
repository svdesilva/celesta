"""Statistical promotion gates, sequential testing, Pareto analysis, and decision memos."""

from __future__ import annotations

import math
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

import numpy as np
import yaml
from pydantic import BaseModel, ConfigDict, Field

from celesta.calibration import CalibrationReport
from celesta.policies import PolicyReport
from celesta.rubrics import EvalResult

__all__ = [
    "BootstrapResult",
    "GateCheck",
    "GateConfig",
    "GateDecision",
    "GateThresholds",
    "ModelCandidate",
    "ParetoPoint",
    "PromotionGate",
    "SPRTResult",
    "SPRTStatus",
    "SPRTTest",
    "Verdict",
    "bootstrap_compare",
    "pareto_frontier",
]

Verdict = Literal["SHIP", "HOLD", "ROLLBACK"]
SPRTStatus = Literal["promote", "reject", "continue"]


class BootstrapResult(BaseModel):
    """Confidence interval and hypothesis test for candidate vs. baseline quality."""

    baseline_mean: float
    candidate_mean: float
    mean_delta: float
    ci_low: float
    ci_high: float
    alpha: float
    n_resamples: int
    paired: bool
    p_value_non_inferior: float


def bootstrap_compare(
    baseline_scores: Sequence[float],
    candidate_scores: Sequence[float],
    *,
    n_resamples: int = 2000,
    alpha: float = 0.05,
    margin: float = 0.0,
    seed: int = 42,
) -> BootstrapResult:
    """Compute paired (when lengths match) or unpaired bootstrap CI for candidate - baseline."""
    if not baseline_scores or not candidate_scores:
        raise ValueError("Both baseline_scores and candidate_scores must be non-empty.")
    if not (0.0 < alpha < 1.0):
        raise ValueError("alpha must be strictly between 0 and 1.")

    base = np.asarray(baseline_scores, dtype=float)
    cand = np.asarray(candidate_scores, dtype=float)
    rng = np.random.default_rng(seed)

    paired = len(base) == len(cand)
    if paired:
        diffs = cand - base
        idx = rng.integers(0, len(diffs), size=(n_resamples, len(diffs)))
        boot_deltas = diffs[idx].mean(axis=1)
    else:
        b_idx = rng.integers(0, len(base), size=(n_resamples, len(base)))
        c_idx = rng.integers(0, len(cand), size=(n_resamples, len(cand)))
        boot_deltas = cand[c_idx].mean(axis=1) - base[b_idx].mean(axis=1)

    obs_delta = float(np.mean(cand) - np.mean(base))
    ci_low = float(np.percentile(boot_deltas, 100.0 * (alpha / 2.0)))
    ci_high = float(np.percentile(boot_deltas, 100.0 * (1.0 - alpha / 2.0)))
    # Fraction of bootstrap draws violating the non-inferiority margin (-margin)
    p_non_inf = float(np.mean(boot_deltas < -abs(margin)))

    return BootstrapResult(
        baseline_mean=round(float(np.mean(base)), 6),
        candidate_mean=round(float(np.mean(cand)), 6),
        mean_delta=round(obs_delta, 6),
        ci_low=round(ci_low, 6),
        ci_high=round(ci_high, 6),
        alpha=alpha,
        n_resamples=n_resamples,
        paired=paired,
        p_value_non_inferior=round(p_non_inf, 6),
    )


class SPRTResult(BaseModel):
    """Outcome of Wald's Sequential Probability Ratio Test on binary pass/fail outcomes."""

    status: SPRTStatus
    n_samples: int
    passes: int
    empirical_pass_rate: float
    log_likelihood_ratio: float
    upper_bound: float
    lower_bound: float


class SPRTTest:
    """Sequential Probability Ratio Test for fast canary/shadow rollout gating."""

    def __init__(
        self,
        p0: float = 0.75,
        p1: float = 0.88,
        alpha: float = 0.05,
        beta: float = 0.10,
    ) -> None:
        if not (0.0 < p0 < p1 < 1.0):
            raise ValueError("Require 0 < p0 < p1 < 1 for SPRT.")
        if not (0.0 < alpha < 0.5 and 0.0 < beta < 0.5):
            raise ValueError("alpha and beta must be in (0, 0.5).")
        self.p0 = p0
        self.p1 = p1
        self.alpha = alpha
        self.beta = beta
        self.upper_bound = math.log((1.0 - beta) / alpha)
        self.lower_bound = math.log(beta / (1.0 - alpha))

    def evaluate(self, outcomes: Sequence[bool | int]) -> SPRTResult:
        """Evaluate a sequential stream of pass (True/1) / fail (False/0) observations."""
        llr = 0.0
        passes = 0
        status: SPRTStatus = "continue"

        step_pass = math.log(self.p1 / self.p0)
        step_fail = math.log((1.0 - self.p1) / (1.0 - self.p0))

        count = 0
        for item in outcomes:
            count += 1
            ok = bool(item)
            if ok:
                passes += 1
                llr += step_pass
            else:
                llr += step_fail

            if llr >= self.upper_bound:
                status = "promote"
                break
            if llr <= self.lower_bound:
                status = "reject"
                break

        rate = (passes / count) if count > 0 else 0.0
        return SPRTResult(
            status=status,
            n_samples=count,
            passes=passes,
            empirical_pass_rate=round(rate, 6),
            log_likelihood_ratio=round(llr, 6),
            upper_bound=round(self.upper_bound, 6),
            lower_bound=round(self.lower_bound, 6),
        )


class ModelCandidate(BaseModel):
    """A candidate model/prompt configuration evaluated on quality, latency, and cost."""

    name: str
    quality_score: float = Field(ge=0.0, le=1.0)
    p95_latency_ms: float = Field(ge=0.0)
    cost_per_task_usd: float = Field(ge=0.0)


class ParetoPoint(BaseModel):
    """Pareto dominance classification for a ModelCandidate."""

    candidate: ModelCandidate
    is_pareto_optimal: bool
    dominated_by: list[str] = Field(default_factory=list)


def pareto_frontier(candidates: Sequence[ModelCandidate]) -> list[ParetoPoint]:
    """Identify non-dominated configurations across (quality ↑, p95_latency ↓, cost ↓)."""
    points: list[ParetoPoint] = []
    for cand in candidates:
        dominators: list[str] = []
        for other in candidates:
            if other.name == cand.name:
                continue
            no_worse = (
                other.quality_score >= cand.quality_score
                and other.p95_latency_ms <= cand.p95_latency_ms
                and other.cost_per_task_usd <= cand.cost_per_task_usd
            )
            strictly_better = (
                other.quality_score > cand.quality_score
                or other.p95_latency_ms < cand.p95_latency_ms
                or other.cost_per_task_usd < cand.cost_per_task_usd
            )
            if no_worse and strictly_better:
                dominators.append(other.name)
        points.append(
            ParetoPoint(
                candidate=cand,
                is_pareto_optimal=(len(dominators) == 0),
                dominated_by=dominators,
            )
        )
    return points


class GateCheck(BaseModel):
    """Individual check outcome inside a PromotionGate decision."""

    name: str
    passed: bool
    severity: Literal["blocker", "warning"] = "blocker"
    detail: str


class GateThresholds(BaseModel):
    """Operational and statistical thresholds governing release promotion.

    Unknown fields are rejected, so a misspelled threshold fails loudly instead of silently
    falling back to its default.
    """

    model_config = ConfigDict(extra="forbid")

    min_pass_rate: float = Field(
        default=0.80, ge=0.0, le=1.0, description="Minimum candidate rubric pass rate."
    )
    max_veto_rate: float = Field(
        default=0.0, ge=0.0, le=1.0, description="Maximum share of candidate samples vetoed."
    )
    max_regression: float = Field(
        default=0.02,
        ge=0.0,
        description="Non-inferiority margin: the bootstrap CI lower bound must be >= -this.",
    )
    min_lift: float = Field(
        default=-0.02, description="Minimum observed mean delta (candidate - baseline)."
    )
    max_p95_latency_ms: float | None = Field(
        default=None, gt=0.0, description="P95 candidate latency budget in ms; null disables."
    )
    max_mean_cost_usd: float | None = Field(
        default=None, ge=0.0, description="Mean candidate cost budget in USD; null disables."
    )
    require_calibrated_judge: bool = Field(
        default=True,
        description="If true, an untrustworthy judge is a blocker; if false, a warning.",
    )
    max_policy_denies: int = Field(
        default=0, ge=0, description="Maximum traces denied by the policy audit."
    )
    correct_pass_rate_for_judge: bool = Field(
        default=False,
        description=(
            "If true and a calibration report is given, rubric_pass_rate uses the "
            "judge-corrected pass rate instead of the observed one."
        ),
    )


class GateConfig(BaseModel):
    """Schema for a `celesta.yml` gate config, as read by `celesta gate`.

    Every key is optional. Unknown keys are rejected at every level.
    """

    model_config = ConfigDict(
        extra="forbid",
        title="celesta gate config",
        json_schema_extra={"$schema": "https://json-schema.org/draft/2020-12/schema"},
    )

    release: str = Field(
        default="candidate", min_length=1, description="Release name shown in the memo."
    )
    pass_threshold: float = Field(
        default=0.75,
        ge=0.0,
        le=1.0,
        description="A sample without an explicit `passed` passes when score >= this and no veto.",
    )
    seed: int = Field(default=42, description="Bootstrap seed, so the decision is reproducible.")
    thresholds: GateThresholds = Field(
        default_factory=GateThresholds, description="Gate thresholds; omitted ones keep defaults."
    )

    @classmethod
    def from_yaml(cls, path: str | Path) -> GateConfig:
        """Load and validate a YAML (or JSON) gate config file. An empty file gives defaults."""
        raw: Any = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        return cls.model_validate({} if raw is None else raw)


class GateDecision(BaseModel):
    """Complete release recommendation and evidence packet."""

    release_name: str
    verdict: Verdict
    checks: list[GateCheck]
    bootstrap: BootstrapResult
    candidate_pass_rate: float
    candidate_veto_rate: float
    judge_corrected_pass_rate: float | None = None
    rollback_triggers: list[str] = Field(default_factory=list)

    def to_markdown(self) -> str:
        """Render an executive-ready AI Launch & Promotion Decision Memo in Markdown."""
        badge = {"SHIP": "SHIP", "HOLD": "HOLD", "ROLLBACK": "ROLLBACK"}[self.verdict]
        lines = [
            f"# Launch Gate Decision Memo — `{self.release_name}`",
            "",
            f"**Verdict:** `{badge}`",
            "",
            "## Statistical Evidence",
            "",
            "| Metric | Value |",
            "|---|---:|",
            f"| Baseline mean quality | `{self.bootstrap.baseline_mean:.4f}` |",
            f"| Candidate mean quality | `{self.bootstrap.candidate_mean:.4f}` |",
            f"| Mean delta (`cand - base`) | `{self.bootstrap.mean_delta:+.4f}` |",
            (
                f"| {int((1 - self.bootstrap.alpha) * 100)}% Bootstrap CI | "
                f"`[{self.bootstrap.ci_low:+.4f}, {self.bootstrap.ci_high:+.4f}]` |"
            ),
            f"| Candidate rubric pass rate | `{self.candidate_pass_rate:.1%}` |",
        ]
        if self.judge_corrected_pass_rate is not None:
            lines.append(f"| Judge-corrected pass rate | `{self.judge_corrected_pass_rate:.1%}` |")
        lines += [
            f"| Candidate hard-veto rate | `{self.candidate_veto_rate:.1%}` |",
            "",
            "## Gate Checks",
            "",
            "| Check | Status | Severity | Detail |",
            "|---|---|---|---|",
        ]
        for chk in self.checks:
            status = "PASS" if chk.passed else "FAIL"
            lines.append(f"| `{chk.name}` | {status} | {chk.severity} | {chk.detail} |")

        if self.rollback_triggers:
            lines.extend(["", "## Rollback Posture & Triggers", ""])
            for trig in self.rollback_triggers:
                lines.append(f"- {trig}")

        return "\n".join(lines) + "\n"


class PromotionGate:
    """Evaluates whether a candidate AI system passes statistical, policy, and operational gates."""

    def __init__(self, thresholds: GateThresholds | None = None) -> None:
        self.thresholds = thresholds or GateThresholds()

    def evaluate(
        self,
        release_name: str,
        baseline_results: Sequence[EvalResult],
        candidate_results: Sequence[EvalResult],
        *,
        policy_reports: Sequence[PolicyReport] | None = None,
        calibration: CalibrationReport | None = None,
        candidate_latencies_ms: Sequence[float] | None = None,
        candidate_costs_usd: Sequence[float] | None = None,
        seed: int = 42,
    ) -> GateDecision:
        """Compute statistical non-regression, guardrail, and calibration checks."""
        if not baseline_results or not candidate_results:
            raise ValueError("Both baseline_results and candidate_results must be non-empty.")

        t = self.thresholds
        base_scores = [r.overall_score for r in baseline_results]
        cand_scores = [r.overall_score for r in candidate_results]
        boot = bootstrap_compare(
            base_scores,
            cand_scores,
            margin=t.max_regression,
            seed=seed,
        )

        pass_rate = sum(1 for r in candidate_results if r.passed) / len(candidate_results)
        veto_rate = sum(1 for r in candidate_results if r.veto_triggered) / len(candidate_results)

        checks: list[GateCheck] = []

        # 1. Statistical non-regression / lift
        non_inferior = boot.ci_low >= -abs(t.max_regression) and boot.mean_delta >= t.min_lift
        checks.append(
            GateCheck(
                name="statistical_non_regression",
                passed=non_inferior,
                severity="blocker",
                detail=(
                    f"Delta={boot.mean_delta:+.4f}, 95% CI=[{boot.ci_low:+.4f}, {boot.ci_high:+.4f}] "
                    f"(allowed floor >= {-abs(t.max_regression):+.4f})."
                ),
            )
        )

        # 2. Candidate pass rate, optionally corrected for the judge's measured error rates
        corrected = calibration.correct_pass_rate(pass_rate) if calibration is not None else None
        if t.correct_pass_rate_for_judge and calibration is not None:
            if corrected is None:
                pass_ok = False
                pass_detail = (
                    f"Observed pass rate {pass_rate:.1%}, but the judge is no better than chance "
                    f"(false_pass={calibration.false_pass_rate:.1%}, "
                    f"false_fail={calibration.false_fail_rate:.1%}), so it cannot be corrected."
                )
            else:
                pass_ok = corrected >= t.min_pass_rate
                pass_detail = (
                    f"Judge-corrected pass rate {corrected:.1%} (observed {pass_rate:.1%}; "
                    f"false_pass={calibration.false_pass_rate:.1%}, "
                    f"false_fail={calibration.false_fail_rate:.1%}) vs minimum {t.min_pass_rate:.1%}."
                )
        else:
            pass_ok = pass_rate >= t.min_pass_rate
            pass_detail = f"Pass rate {pass_rate:.1%} vs minimum {t.min_pass_rate:.1%}."
        checks.append(
            GateCheck(
                name="rubric_pass_rate",
                passed=pass_ok,
                severity="blocker",
                detail=pass_detail,
            )
        )

        # 3. Hard veto ceiling
        checks.append(
            GateCheck(
                name="hard_veto_rate",
                passed=(veto_rate <= t.max_veto_rate),
                severity="blocker",
                detail=f"Veto rate {veto_rate:.1%} vs max {t.max_veto_rate:.1%}.",
            )
        )

        # 4. Policy guardrails
        if policy_reports is not None:
            denies = sum(1 for p in policy_reports if p.effective_action == "deny")
            approvals = sum(1 for p in policy_reports if p.effective_action == "require_approval")
            checks.append(
                GateCheck(
                    name="policy_guardrails",
                    passed=(denies <= t.max_policy_denies),
                    severity="blocker",
                    detail=f"Denied traces={denies} (max={t.max_policy_denies}), approval-gated={approvals}.",
                )
            )

        # 5. Judge calibration trustworthiness
        if calibration is not None:
            checks.append(
                GateCheck(
                    name="judge_calibration",
                    passed=calibration.is_trustworthy,
                    severity="blocker" if t.require_calibrated_judge else "warning",
                    detail=(
                        f"kappa={calibration.cohens_kappa:.3f}, ECE={calibration.ece:.3f}, "
                        f"false_pass={calibration.false_pass_rate:.1%}."
                    ),
                )
            )

        # 6. Latency P95
        if t.max_p95_latency_ms is not None and candidate_latencies_ms:
            p95 = float(np.percentile(np.asarray(candidate_latencies_ms, dtype=float), 95))
            checks.append(
                GateCheck(
                    name="p95_latency_budget",
                    passed=(p95 <= t.max_p95_latency_ms),
                    severity="blocker",
                    detail=f"P95 latency {p95:.1f}ms vs budget {t.max_p95_latency_ms:.1f}ms.",
                )
            )

        # 7. Cost per task
        if t.max_mean_cost_usd is not None and candidate_costs_usd:
            mean_cost = float(np.mean(np.asarray(candidate_costs_usd, dtype=float)))
            checks.append(
                GateCheck(
                    name="mean_cost_budget",
                    passed=(mean_cost <= t.max_mean_cost_usd),
                    severity="blocker",
                    detail=f"Mean cost ${mean_cost:.4f} vs budget ${t.max_mean_cost_usd:.4f}.",
                )
            )

        failed_blockers = [c for c in checks if not c.passed and c.severity == "blocker"]
        severe_regression = boot.ci_high < 0.0 or veto_rate > max(0.05, t.max_veto_rate)
        if not failed_blockers:
            verdict: Verdict = "SHIP"
        elif severe_regression:
            verdict = "ROLLBACK"
        else:
            verdict = "HOLD"

        rollback_triggers = [
            f"Auto-rollback if canary veto rate exceeds {max(0.01, t.max_veto_rate):.1%}.",
            f"Auto-rollback if SPRT canary drops below baseline minus {t.max_regression:.2f}.",
        ]
        if t.max_p95_latency_ms is not None:
            rollback_triggers.append(
                f"Page on-call & shed traffic if P95 latency > {t.max_p95_latency_ms:.0f}ms for 5m."
            )

        return GateDecision(
            release_name=release_name,
            verdict=verdict,
            checks=checks,
            bootstrap=boot,
            candidate_pass_rate=round(pass_rate, 6),
            candidate_veto_rate=round(veto_rate, 6),
            judge_corrected_pass_rate=corrected,
            rollback_triggers=rollback_triggers,
        )
