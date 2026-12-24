"""Statistical calibration diagnostics comparing automated LLM judges against human ground truth."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence

import numpy as np
from pydantic import BaseModel, Field

__all__ = [
    "CalibrationPair",
    "CalibrationReport",
    "JudgeCalibrator",
    "ReliabilityBin",
    "SliceCalibration",
]


class CalibrationPair(BaseModel):
    """A paired human ground-truth score and automated judge prediction."""

    sample_id: str
    human_score: float = Field(ge=0.0, le=1.0)
    judge_score: float = Field(ge=0.0, le=1.0)
    judge_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    slice_name: str = "all"


class ReliabilityBin(BaseModel):
    """Single bin of a reliability diagram for Expected Calibration Error (ECE)."""

    bin_lower: float
    bin_upper: float
    count: int
    avg_confidence: float
    empirical_accuracy: float


class SliceCalibration(BaseModel):
    """Calibration metrics scoped to a named evaluation slice."""

    slice_name: str
    sample_count: int
    cohens_kappa: float
    spearman_rho: float
    mae: float
    mean_bias: float
    false_pass_rate: float
    false_fail_rate: float


class CalibrationReport(BaseModel):
    """Full judge-vs-human alignment and calibration diagnostic report."""

    sample_count: int
    pass_threshold: float
    raw_agreement: float
    cohens_kappa: float
    pearson_r: float
    spearman_rho: float
    mae: float
    mean_bias: float
    false_pass_rate: float
    false_fail_rate: float
    ece: float
    is_trustworthy: bool
    warnings: list[str] = Field(default_factory=list)
    reliability_bins: list[ReliabilityBin] = Field(default_factory=list)
    slices: list[SliceCalibration] = Field(default_factory=list)

    def correct_pass_rate(self, observed_pass_rate: float) -> float | None:
        """Estimate the true pass rate from a judge-measured one (Rogan-Gladen).

        With the judge's sensitivity ``1 - false_fail_rate`` and specificity
        ``1 - false_pass_rate``, the expected observed rate is
        ``true * sensitivity + (1 - true) * false_pass_rate``. Solving for ``true`` gives
        ``(observed - false_pass_rate) / (sensitivity + specificity - 1)``, clipped to [0, 1].

        Returns ``None`` when the judge is no better than chance
        (``sensitivity + specificity <= 1``), because the observed rate then carries no
        information about the true one. The error rates are treated as known; their own
        sampling uncertainty from the calibration set is not propagated.
        """
        if not (0.0 <= observed_pass_rate <= 1.0):
            raise ValueError("observed_pass_rate must be in [0, 1].")
        youden = (1.0 - self.false_fail_rate) + (1.0 - self.false_pass_rate) - 1.0
        if youden <= 1e-9:
            return None
        corrected = (observed_pass_rate - self.false_pass_rate) / youden
        return round(float(min(1.0, max(0.0, corrected))), 6)


def _rankdata(values: np.ndarray) -> np.ndarray:
    """Compute average ranks for tie-aware Spearman correlation."""
    n = len(values)
    order = np.argsort(values, kind="mergesort")
    ranks = np.empty(n, dtype=float)
    i = 0
    while i < n:
        j = i + 1
        while j < n and values[order[j]] == values[order[i]]:
            j += 1
        avg_rank = 0.5 * (i + j - 1) + 1.0
        for k in range(i, j):
            ranks[order[k]] = avg_rank
        i = j
    return ranks


def _pearson(x: np.ndarray, y: np.ndarray) -> float:
    if len(x) < 2:
        return 0.0
    xc = x - np.mean(x)
    yc = y - np.mean(y)
    denom = float(np.sqrt(np.sum(xc * xc) * np.sum(yc * yc)))
    if denom <= 1e-12:
        return 1.0 if np.allclose(x, y) else 0.0
    return float(np.clip(np.sum(xc * yc) / denom, -1.0, 1.0))


def _cohens_kappa(y_true_bin: np.ndarray, y_pred_bin: np.ndarray) -> tuple[float, float]:
    n = len(y_true_bin)
    if n == 0:
        return 0.0, 0.0
    po = float(np.mean(y_true_bin == y_pred_bin))
    p_true_1 = float(np.mean(y_true_bin))
    p_pred_1 = float(np.mean(y_pred_bin))
    pe = p_true_1 * p_pred_1 + (1.0 - p_true_1) * (1.0 - p_pred_1)
    if abs(1.0 - pe) <= 1e-12:
        return po, (1.0 if po >= 1.0 - 1e-12 else 0.0)
    return po, float((po - pe) / (1.0 - pe))


def _error_rates(y_true_bin: np.ndarray, y_pred_bin: np.ndarray) -> tuple[float, float]:
    neg_mask = y_true_bin == 0
    pos_mask = y_true_bin == 1
    false_pass = float(np.mean(y_pred_bin[neg_mask] == 1)) if np.any(neg_mask) else 0.0
    false_fail = float(np.mean(y_pred_bin[pos_mask] == 0)) if np.any(pos_mask) else 0.0
    return false_pass, false_fail


def _compute_ece(
    y_true_bin: np.ndarray,
    confidences: np.ndarray,
    n_bins: int,
) -> tuple[float, list[ReliabilityBin]]:
    n = len(y_true_bin)
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    bins: list[ReliabilityBin] = []

    for idx in range(n_bins):
        lo, hi = float(edges[idx]), float(edges[idx + 1])
        if idx == n_bins - 1:
            mask = (confidences >= lo) & (confidences <= hi)
        else:
            mask = (confidences >= lo) & (confidences < hi)
        count = int(np.sum(mask))
        if count == 0:
            bins.append(
                ReliabilityBin(
                    bin_lower=round(lo, 4),
                    bin_upper=round(hi, 4),
                    count=0,
                    avg_confidence=0.0,
                    empirical_accuracy=0.0,
                )
            )
            continue
        avg_conf = float(np.mean(confidences[mask]))
        emp_acc = float(np.mean(y_true_bin[mask]))
        ece += (count / n) * abs(emp_acc - avg_conf)
        bins.append(
            ReliabilityBin(
                bin_lower=round(lo, 4),
                bin_upper=round(hi, 4),
                count=count,
                avg_confidence=round(avg_conf, 6),
                empirical_accuracy=round(emp_acc, 6),
            )
        )

    return float(ece), bins


class JudgeCalibrator:
    """Evaluates whether an automated judge is calibrated enough to gate releases."""

    def __init__(
        self,
        pass_threshold: float = 0.75,
        min_kappa: float = 0.60,
        max_ece: float = 0.12,
        max_false_pass_rate: float = 0.15,
        n_bins: int = 10,
    ) -> None:
        self.pass_threshold = pass_threshold
        self.min_kappa = min_kappa
        self.max_ece = max_ece
        self.max_false_pass_rate = max_false_pass_rate
        self.n_bins = max(2, n_bins)

    def evaluate(self, pairs: Sequence[CalibrationPair]) -> CalibrationReport:
        """Compute alignment, correlation, calibration error, and slice warnings."""
        if not pairs:
            raise ValueError("Calibration requires at least one CalibrationPair.")

        human = np.array([p.human_score for p in pairs], dtype=float)
        judge = np.array([p.judge_score for p in pairs], dtype=float)
        confs = np.array(
            [
                p.judge_confidence if p.judge_confidence is not None else p.judge_score
                for p in pairs
            ],
            dtype=float,
        )

        human_bin = (human >= self.pass_threshold).astype(int)
        judge_bin = (judge >= self.pass_threshold).astype(int)

        raw_agree, kappa = _cohens_kappa(human_bin, judge_bin)
        pearson_r = _pearson(human, judge)
        spearman_rho = _pearson(_rankdata(human), _rankdata(judge))
        mae = float(np.mean(np.abs(judge - human)))
        mean_bias = float(np.mean(judge - human))
        false_pass, false_fail = _error_rates(human_bin, judge_bin)
        ece, bins = _compute_ece(human_bin, np.clip(confs, 0.0, 1.0), self.n_bins)

        slice_groups: dict[str, list[CalibrationPair]] = defaultdict(list)
        for p in pairs:
            slice_groups[p.slice_name].append(p)

        slice_reports: list[SliceCalibration] = []
        if len(slice_groups) > 1 or "all" not in slice_groups:
            for sname, s_pairs in sorted(slice_groups.items()):
                sh = np.array([p.human_score for p in s_pairs], dtype=float)
                sj = np.array([p.judge_score for p in s_pairs], dtype=float)
                sh_bin = (sh >= self.pass_threshold).astype(int)
                sj_bin = (sj >= self.pass_threshold).astype(int)
                _, sk = _cohens_kappa(sh_bin, sj_bin)
                s_rho = _pearson(_rankdata(sh), _rankdata(sj))
                sfp, sff = _error_rates(sh_bin, sj_bin)
                slice_reports.append(
                    SliceCalibration(
                        slice_name=sname,
                        sample_count=len(s_pairs),
                        cohens_kappa=round(sk, 6),
                        spearman_rho=round(s_rho, 6),
                        mae=round(float(np.mean(np.abs(sj - sh))), 6),
                        mean_bias=round(float(np.mean(sj - sh)), 6),
                        false_pass_rate=round(sfp, 6),
                        false_fail_rate=round(sff, 6),
                    )
                )

        warnings: list[str] = []
        if len(pairs) < 20:
            warnings.append(
                f"Low sample size (n={len(pairs)}): calibration estimates have high variance."
            )
        if kappa < self.min_kappa:
            warnings.append(
                f"Cohen's kappa ({kappa:.3f}) is below minimum threshold ({self.min_kappa:.3f})."
            )
        if ece > self.max_ece:
            warnings.append(
                f"Expected Calibration Error ({ece:.3f}) exceeds limit ({self.max_ece:.3f})."
            )
        if false_pass > self.max_false_pass_rate:
            warnings.append(
                f"Judge false-pass rate ({false_pass:.1%}) exceeds limit ({self.max_false_pass_rate:.1%})."
            )
        if mean_bias > 0.10:
            warnings.append(f"Judge exhibits leniency bias (+{mean_bias:.3f} vs human scores).")
        elif mean_bias < -0.10:
            warnings.append(f"Judge exhibits harshness bias ({mean_bias:.3f} vs human scores).")

        for sr in slice_reports:
            if sr.sample_count >= 5 and sr.cohens_kappa < self.min_kappa:
                warnings.append(
                    f"Slice {sr.slice_name!r} under-calibrated (kappa={sr.cohens_kappa:.3f})."
                )

        trustworthy = (
            kappa >= self.min_kappa
            and ece <= self.max_ece
            and false_pass <= self.max_false_pass_rate
        )

        return CalibrationReport(
            sample_count=len(pairs),
            pass_threshold=self.pass_threshold,
            raw_agreement=round(raw_agree, 6),
            cohens_kappa=round(kappa, 6),
            pearson_r=round(pearson_r, 6),
            spearman_rho=round(spearman_rho, 6),
            mae=round(mae, 6),
            mean_bias=round(mean_bias, 6),
            false_pass_rate=round(false_pass, 6),
            false_fail_rate=round(false_fail, 6),
            ece=round(ece, 6),
            is_trustworthy=trustworthy,
            warnings=warnings,
            reliability_bins=bins,
            slices=slice_reports,
        )
