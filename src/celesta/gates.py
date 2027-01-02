"""Statistical promotion gates, sequential testing, Pareto analysis, and decision memos."""

from __future__ import annotations

import difflib
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from statistics import NormalDist
from typing import Any, Literal

import numpy as np
import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from celesta.calibration import CalibrationReport
from celesta.policies import PolicyReport
from celesta.rubrics import EvalResult

__all__ = [
    "BootstrapResult",
    "EquivalenceResult",
    "GateCheck",
    "GateConfig",
    "GateDecision",
    "GateThresholds",
    "ModelCandidate",
    "ParetoPoint",
    "PowerCurve",
    "PowerPoint",
    "PromotionGate",
    "SPRTResult",
    "SPRTStatus",
    "SPRTTest",
    "SegmentResult",
    "Verdict",
    "bootstrap_compare",
    "equivalence_test",
    "format_config_errors",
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


def _bootstrap_deltas(
    baseline_scores: Sequence[float],
    candidate_scores: Sequence[float],
    *,
    n_resamples: int,
    seed: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, bool]:
    """Resampled means of candidate - baseline: paired when the lengths match, else unpaired."""
    if not baseline_scores or not candidate_scores:
        raise ValueError("Both baseline_scores and candidate_scores must be non-empty.")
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
    return base, cand, boot_deltas, paired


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
    if not (0.0 < alpha < 1.0):
        raise ValueError("alpha must be strictly between 0 and 1.")
    base, cand, boot_deltas, paired = _bootstrap_deltas(
        baseline_scores, candidate_scores, n_resamples=n_resamples, seed=seed
    )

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


class EquivalenceResult(BaseModel):
    """Two one-sided tests (TOST) that candidate and baseline quality differ by less than a margin."""

    margin: float
    alpha: float
    mean_delta: float
    ci_low: float
    ci_high: float
    p_value_lower: float
    p_value_upper: float
    p_value: float
    equivalent: bool
    n_resamples: int
    paired: bool


def equivalence_test(
    baseline_scores: Sequence[float],
    candidate_scores: Sequence[float],
    *,
    margin: float,
    n_resamples: int = 2000,
    alpha: float = 0.05,
    seed: int = 42,
) -> EquivalenceResult:
    """Bootstrap TOST: is the candidate-minus-baseline delta within ``±margin``?

    Two one-sided tests, each at level ``alpha``, reject ``delta <= -margin`` and
    ``delta >= +margin``. Both reject when the ``1 - 2 * alpha`` percentile interval of
    the resampled delta lies inside ``(-margin, +margin)``, so the result reports that
    interval (90% for the default ``alpha=0.05``) and ``equivalent`` is true when it does.
    The one-sided p-values are bootstrap tail fractions, as in :func:`bootstrap_compare`:
    the share of resampled deltas at or beyond each bound. ``p_value`` is their maximum,
    the TOST p-value; up to percentile interpolation it is ``<= alpha`` exactly when
    ``equivalent`` holds.

    Resampling is identical to ``bootstrap_compare`` with the same ``seed``, paired when
    the two lists have the same length.
    """
    if margin <= 0.0:
        raise ValueError("margin must be > 0; equivalence needs a non-empty band.")
    if not (0.0 < alpha < 0.5):
        raise ValueError("alpha must be strictly between 0 and 0.5.")
    base, cand, boot_deltas, paired = _bootstrap_deltas(
        baseline_scores, candidate_scores, n_resamples=n_resamples, seed=seed
    )

    obs_delta = float(np.mean(cand) - np.mean(base))
    ci_low = float(np.percentile(boot_deltas, 100.0 * alpha))
    ci_high = float(np.percentile(boot_deltas, 100.0 * (1.0 - alpha)))
    p_lower = float(np.mean(boot_deltas <= -margin))
    p_upper = float(np.mean(boot_deltas >= margin))

    return EquivalenceResult(
        margin=margin,
        alpha=alpha,
        mean_delta=round(obs_delta, 6),
        ci_low=round(ci_low, 6),
        ci_high=round(ci_high, 6),
        p_value_lower=round(p_lower, 6),
        p_value_upper=round(p_upper, 6),
        p_value=round(max(p_lower, p_upper), 6),
        equivalent=(-margin < ci_low and ci_high < margin),
        n_resamples=n_resamples,
        paired=paired,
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
    equivalence_margin: float | None = Field(
        default=None,
        gt=0.0,
        description=(
            "equivalence check (TOST): the 90% bootstrap CI of the delta must lie within "
            "+/- this, so a quality-neutral change is neither worse nor better than the "
            "baseline by more than the margin. null disables it."
        ),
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
    min_power: float | None = Field(
        default=0.8,
        gt=0.0,
        lt=1.0,
        description=(
            "Power the eval set should have to detect a max_regression-sized drop; "
            "drives the sample_size check. null disables it."
        ),
    )
    require_adequate_sample: bool = Field(
        default=False,
        description="If true, a failing sample_size check blocks; if false, it only warns.",
    )
    max_segment_regression: float = Field(
        default=0.05,
        gt=0.0,
        description=(
            "segment_non_regression: a segment fails when its Bonferroni-adjusted CI is "
            "entirely below 0 and its mean delta is below -this."
        ),
    )
    min_segment_size: int = Field(
        default=20, ge=2, description="Segments with fewer paired samples are reported, not judged."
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


class PowerPoint(BaseModel):
    """One sample size on a `PowerCurve`."""

    sample_size: int
    detectable_margin: float
    power: float
    current: bool = False
    required: bool = False


class PowerCurve(BaseModel):
    """How the non-regression check's sensitivity scales with the size of the eval set.

    For each ``sample_size``, ``detectable_margin`` is the smallest regression the check
    detects with ``target_power``, and ``power`` is the probability that an equally good
    candidate passes the check against ``margin`` (the configured ``max_regression``).
    """

    delta_std: float
    margin: float
    alpha: float
    target_power: float
    required_sample_size: int
    points: list[PowerPoint]

    def to_markdown(self) -> str:
        """Render the curve as a Markdown table, marking the current and required sizes."""
        lines = [
            f"Per-sample delta sd `{self.delta_std:.3f}`, margin `{self.margin:.3f}`, "
            f"alpha `{self.alpha:.2f}`, target power `{self.target_power:.0%}`.",
            "",
            f"| Samples | Detectable margin | Power vs `{self.margin:.3f}` |",
            "|---:|---:|---:|",
        ]
        for point in self.points:
            notes = [
                n for n, flag in (("this run", point.current), ("needed", point.required)) if flag
            ]
            label = f"{point.sample_size}" + (f" ({', '.join(notes)})" if notes else "")
            lines.append(f"| {label} | `{point.detectable_margin:.3f}` | `{point.power:.0%}` |")
        return "\n".join(lines) + "\n"


def _fields_at(model: type[BaseModel], path: Sequence[str]) -> type[BaseModel] | None:
    """The nested model reached by following ``path`` through ``model``'s fields, if any."""
    current: type[BaseModel] | None = model
    for step in path:
        if current is None or step not in current.model_fields:
            return None
        annotation = current.model_fields[step].annotation
        current = (
            annotation
            if isinstance(annotation, type) and issubclass(annotation, BaseModel)
            else None
        )
    return current


_BOUNDS = {
    "greater_than_equal": (">=", "ge"),
    "greater_than": (">", "gt"),
    "less_than_equal": ("<=", "le"),
    "less_than": ("<", "lt"),
}
_EXPECTED = {
    "float": "a number",
    "int": "an integer",
    "bool": "true or false",
    "string": "a string",
}


def format_config_errors(exc: ValidationError) -> list[str]:
    """One line per problem in a gate config, for people rather than for pydantic.

    Each line names the key by its dotted path and says what was expected, for example
    ``thresholds.min_pass_rat: unknown key (did you mean 'min_pass_rate'?)`` or
    ``thresholds.max_regression: must be >= 0 (got -0.02)``. Keys given at the wrong level
    are pointed to the right one.
    """
    lines: list[str] = []
    for err in exc.errors():
        loc = tuple(str(part) for part in err["loc"])
        path = ".".join(loc) or "top level"
        kind = str(err["type"])
        given = err.get("input")
        if kind == "extra_forbidden":
            key = loc[-1]
            model = _fields_at(GateConfig, loc[:-1])
            names = sorted(model.model_fields) if model is not None else []
            close = difflib.get_close_matches(key, names, n=1, cutoff=0.6)
            if close:
                hint = f"did you mean {close[0]!r}?"
            elif model is GateConfig and key in GateThresholds.model_fields:
                hint = "it belongs under 'thresholds'"
            elif model is GateThresholds and key in GateConfig.model_fields:
                hint = "it is a top-level key, not a threshold"
            else:
                hint = f"valid keys: {', '.join(names)}" if names else "no keys are accepted here"
            lines.append(f"{path}: unknown key ({hint})")
        elif kind == "model_type":
            lines.append(
                f"{path}: must be a mapping of keys to values (got {type(given).__name__})"
            )
        elif kind in _BOUNDS:
            op, ctx_key = _BOUNDS[kind]
            bound = err.get("ctx", {}).get(ctx_key)
            lines.append(f"{path}: must be {op} {bound:g} (got {given!r})")
        elif kind == "string_too_short":
            lines.append(f"{path}: must not be empty")
        elif kind.split("_")[0] in _EXPECTED:
            lines.append(f"{path}: must be {_EXPECTED[kind.split('_')[0]]} (got {given!r})")
        else:
            lines.append(f"{path}: {err['msg']} (got {given!r})")
    return lines


class SegmentResult(BaseModel):
    """Candidate-vs-baseline comparison within one segment of the eval set."""

    segment: str
    sample_count: int
    baseline_mean: float | None = None
    candidate_mean: float | None = None
    mean_delta: float | None = None
    ci_low: float | None = None
    ci_high: float | None = None
    alpha: float | None = None
    judged: bool
    regressed: bool = False


class GateDecision(BaseModel):
    """Complete release recommendation and evidence packet.

    This is what ``celesta gate --json`` and the GitHub Action's ``json-path`` output write.
    Its JSON Schema is published at ``docs/schemas/celesta-gate-decision.schema.json`` for
    downstream tooling; a test keeps the file in sync with the model.
    """

    model_config = ConfigDict(
        title="celesta gate decision",
        json_schema_extra={"$schema": "https://json-schema.org/draft/2020-12/schema"},
    )

    release_name: str
    verdict: Verdict
    checks: list[GateCheck]
    bootstrap: BootstrapResult
    equivalence: EquivalenceResult | None = None
    candidate_pass_rate: float
    candidate_veto_rate: float
    judge_corrected_pass_rate: float | None = None
    sample_count: int | None = None
    required_sample_size: int | None = None
    power_curve: PowerCurve | None = None
    segments: list[SegmentResult] = Field(default_factory=list)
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
        ]
        if self.equivalence is not None:
            eq = self.equivalence
            lines.append(
                f"| {int((1 - 2 * eq.alpha) * 100)}% TOST interval (margin ±{eq.margin:.4f}) | "
                f"`[{eq.ci_low:+.4f}, {eq.ci_high:+.4f}]` |"
            )
        lines.append(f"| Candidate rubric pass rate | `{self.candidate_pass_rate:.1%}` |")
        if self.required_sample_size is not None and self.sample_count is not None:
            lines.append(
                f"| Samples (needed for the power target) | "
                f"`{self.sample_count}` (`{self.required_sample_size}`) |"
            )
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

        if self.segments:
            lines.extend(
                [
                    "",
                    "## Segments",
                    "",
                    "| Segment | Samples | Delta | Adjusted CI | Status |",
                    "|---|---:|---:|---|---|",
                ]
            )
            for seg in self.segments:
                if not seg.judged or seg.mean_delta is None:
                    lines.append(f"| `{seg.segment}` | {seg.sample_count} | | | too small |")
                    continue
                ci_level = 1.0 - (seg.alpha or 0.0)
                status = "REGRESSED" if seg.regressed else "ok"
                lines.append(
                    f"| `{seg.segment}` | {seg.sample_count} | `{seg.mean_delta:+.4f}` | "
                    f"{ci_level:.1%} `[{seg.ci_low:+.4f}, {seg.ci_high:+.4f}]` | {status} |"
                )

        if self.power_curve is not None:
            lines.extend(["", "## Power Curve", "", self.power_curve.to_markdown().rstrip("\n")])

        if self.rollback_triggers:
            lines.extend(["", "## Rollback Posture & Triggers", ""])
            for trig in self.rollback_triggers:
                lines.append(f"- {trig}")

        return "\n".join(lines) + "\n"


class PromotionGate:
    """Evaluates whether a candidate AI system passes statistical, policy, and operational gates."""

    def __init__(self, thresholds: GateThresholds | None = None) -> None:
        self.thresholds = thresholds or GateThresholds()

    @staticmethod
    def required_sample_size(
        delta_std: float,
        margin: float,
        *,
        alpha: float = 0.05,
        power: float = 0.8,
    ) -> int:
        """Samples needed for the non-regression check to pass with probability ``power``.

        Assumes the candidate is truly as good as the baseline and that the per-sample
        score delta (candidate - baseline, paired) has standard deviation ``delta_std``.
        The check needs the two-sided ``1 - alpha`` CI lower bound to clear ``-margin``,
        which gives ``n = ((z(1 - alpha/2) + z(power)) * delta_std / margin) ** 2``.
        """
        if margin <= 0.0:
            raise ValueError("margin must be > 0; a zero margin needs infinitely many samples.")
        if delta_std < 0.0:
            raise ValueError("delta_std must be >= 0.")
        if not (0.0 < alpha < 1.0 and 0.0 < power < 1.0):
            raise ValueError("alpha and power must be strictly between 0 and 1.")
        normal = NormalDist()
        z = normal.inv_cdf(1.0 - alpha / 2.0) + normal.inv_cdf(power)
        return max(2, math.ceil((z * delta_std / margin) ** 2))

    @classmethod
    def power_curve(
        cls,
        delta_std: float,
        margin: float,
        *,
        alpha: float = 0.05,
        power: float = 0.8,
        sample_sizes: Sequence[int] | None = None,
        current_sample_size: int | None = None,
    ) -> PowerCurve:
        """Detectable margin and achieved power of the non-regression check by sample size.

        Uses the same normal approximation as ``required_sample_size``. At ``n`` samples the
        smallest margin detected with probability ``power`` is
        ``(z(1 - alpha/2) + z(power)) * delta_std / sqrt(n)``, and an equally good candidate
        passes the check against ``margin`` with probability
        ``Phi(margin * sqrt(n) / delta_std - z(1 - alpha/2))``. ``sample_sizes`` defaults to
        25, 50, ..., 3200; the required size and ``current_sample_size`` are always included.
        """
        required = cls.required_sample_size(delta_std, margin, alpha=alpha, power=power)
        normal = NormalDist()
        z_alpha = normal.inv_cdf(1.0 - alpha / 2.0)
        z_total = z_alpha + normal.inv_cdf(power)
        sizes = set(sample_sizes if sample_sizes is not None else (25 * 2**k for k in range(8)))
        sizes.add(required)
        if current_sample_size is not None:
            sizes.add(current_sample_size)
        if any(n < 2 for n in sizes):
            raise ValueError("Every sample size must be >= 2.")
        points: list[PowerPoint] = []
        for n in sorted(sizes):
            if delta_std <= 0.0:
                detectable, achieved = 0.0, 1.0
            else:
                detectable = z_total * delta_std / math.sqrt(n)
                achieved = normal.cdf(margin * math.sqrt(n) / delta_std - z_alpha)
            points.append(
                PowerPoint(
                    sample_size=n,
                    detectable_margin=round(detectable, 6),
                    power=round(achieved, 6),
                    current=n == current_sample_size,
                    required=n == required,
                )
            )
        return PowerCurve(
            delta_std=round(delta_std, 6),
            margin=margin,
            alpha=alpha,
            target_power=power,
            required_sample_size=required,
            points=points,
        )

    def _compare_segments(
        self,
        baseline_results: Sequence[EvalResult],
        candidate_results: Sequence[EvalResult],
        segments: Mapping[str, str],
        *,
        alpha: float,
        seed: int,
    ) -> list[SegmentResult]:
        """Paired bootstrap per segment, with a Bonferroni-adjusted alpha."""
        t = self.thresholds
        base_by_id = {r.sample_id: r.overall_score for r in baseline_results}
        cand_by_id = {r.sample_id: r.overall_score for r in candidate_results}
        members: dict[str, list[str]] = {}
        for sample_id, name in segments.items():
            if sample_id in base_by_id and sample_id in cand_by_id:
                members.setdefault(name, []).append(sample_id)
        for name in set(segments.values()):
            members.setdefault(name, [])

        judged = [n for n, ids in members.items() if len(ids) >= t.min_segment_size]
        seg_alpha = alpha / len(judged) if judged else alpha
        # Enough resamples that each tail of the adjusted CI holds at least ~20 draws.
        n_resamples = min(20000, max(2000, math.ceil(40.0 / seg_alpha)))

        results: list[SegmentResult] = []
        for name in sorted(members):
            ids = sorted(members[name])
            if name not in judged:
                results.append(SegmentResult(segment=name, sample_count=len(ids), judged=False))
                continue
            boot = bootstrap_compare(
                [base_by_id[i] for i in ids],
                [cand_by_id[i] for i in ids],
                n_resamples=n_resamples,
                alpha=seg_alpha,
                seed=seed,
            )
            regressed = boot.ci_high < 0.0 and boot.mean_delta < -t.max_segment_regression
            results.append(
                SegmentResult(
                    segment=name,
                    sample_count=len(ids),
                    baseline_mean=boot.baseline_mean,
                    candidate_mean=boot.candidate_mean,
                    mean_delta=boot.mean_delta,
                    ci_low=boot.ci_low,
                    ci_high=boot.ci_high,
                    alpha=round(seg_alpha, 6),
                    judged=True,
                    regressed=regressed,
                )
            )
        return results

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
        segments: Mapping[str, str] | None = None,
        seed: int = 42,
    ) -> GateDecision:
        """Compute statistical non-regression, guardrail, and calibration checks.

        ``segments`` maps ``sample_id`` to a segment name (a language, customer tier, task
        type). When given, each segment with at least ``min_segment_size`` samples present
        in both runs is compared on its own, pairing samples by ``sample_id``.
        """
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

        # 1b. Equivalence (TOST) for changes that should not move quality either way
        equivalence: EquivalenceResult | None = None
        if t.equivalence_margin is not None:
            equivalence = equivalence_test(
                base_scores,
                cand_scores,
                margin=t.equivalence_margin,
                alpha=boot.alpha,
                n_resamples=boot.n_resamples,
                seed=seed,
            )
            level = int((1 - 2 * equivalence.alpha) * 100)
            checks.append(
                GateCheck(
                    name="equivalence",
                    passed=equivalence.equivalent,
                    severity="blocker",
                    detail=(
                        f"TOST at alpha={equivalence.alpha:.2f}: {level}% CI="
                        f"[{equivalence.ci_low:+.4f}, {equivalence.ci_high:+.4f}] "
                        f"{'within' if equivalence.equivalent else 'not within'} "
                        f"±{equivalence.margin:.4f} (p={equivalence.p_value:.3f})."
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

        # 2b. Is the eval set large enough to detect a max_regression-sized drop?
        sample_count: int | None = None
        required_n: int | None = None
        curve: PowerCurve | None = None
        if t.min_power is not None and t.max_regression > 0.0:
            base_arr = np.asarray(base_scores, dtype=float)
            cand_arr = np.asarray(cand_scores, dtype=float)
            if boot.paired:
                sample_count = len(cand_arr)
                delta_std = float(np.std(cand_arr - base_arr, ddof=1)) if sample_count > 1 else 0.0
            else:
                sample_count = min(len(base_arr), len(cand_arr))
                var_b = float(np.var(base_arr, ddof=1)) if len(base_arr) > 1 else 0.0
                var_c = float(np.var(cand_arr, ddof=1)) if len(cand_arr) > 1 else 0.0
                delta_std = math.sqrt(var_b + var_c)
            required_n = self.required_sample_size(
                delta_std, t.max_regression, alpha=boot.alpha, power=t.min_power
            )
            curve = self.power_curve(
                delta_std,
                t.max_regression,
                alpha=boot.alpha,
                power=t.min_power,
                current_sample_size=sample_count,
            )
            here = next(p for p in curve.points if p.current)
            checks.append(
                GateCheck(
                    name="sample_size",
                    passed=sample_count >= required_n,
                    severity="blocker" if t.require_adequate_sample else "warning",
                    detail=(
                        f"{sample_count} {'paired ' if boot.paired else ''}samples; "
                        f"{required_n} needed for {t.min_power:.0%} power against a "
                        f"{t.max_regression:.3f} regression (delta sd={delta_std:.3f}). "
                        f"Power at this size: {here.power:.0%}; smallest margin this set "
                        f"supports: {here.detectable_margin:.3f}."
                    ),
                )
            )

        # 2c. Per-segment non-regression, Bonferroni-adjusted across judged segments
        segment_results: list[SegmentResult] = []
        if segments is not None:
            segment_results = self._compare_segments(
                baseline_results, candidate_results, segments, alpha=boot.alpha, seed=seed
            )
            judged = [s for s in segment_results if s.judged]
            regressed = [s for s in segment_results if s.regressed]
            skipped = len(segment_results) - len(judged)
            if regressed:
                worst = ", ".join(
                    f"{s.segment} ({s.mean_delta:+.3f}, CI [{s.ci_low:+.3f}, {s.ci_high:+.3f}])"
                    for s in sorted(regressed, key=lambda s: s.mean_delta or 0.0)
                )
                summary = f"Regressed: {worst}."
            else:
                summary = "No segment regressed."
            alpha_note = f" at alpha={boot.alpha / len(judged):.4f} each" if judged else ""
            checks.append(
                GateCheck(
                    name="segment_non_regression",
                    passed=not regressed,
                    severity="blocker",
                    detail=(
                        f"{len(judged)} segment(s) judged{alpha_note} "
                        f"(drop > {t.max_segment_regression:.3f} with CI below 0); "
                        f"{skipped} too small (< {t.min_segment_size}). {summary}"
                    ),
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
            equivalence=equivalence,
            candidate_pass_rate=round(pass_rate, 6),
            candidate_veto_rate=round(veto_rate, 6),
            judge_corrected_pass_rate=corrected,
            sample_count=sample_count,
            required_sample_size=required_n,
            power_curve=curve,
            segments=segment_results,
            rollback_triggers=rollback_triggers,
        )
