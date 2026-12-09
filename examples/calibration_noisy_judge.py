"""Judge calibration on the public noisy benchmark set, reported honestly.

Runs `JudgeCalibrator` on `benchmarks/data/noisy_judge_v1.jsonl` (240 synthetic rows,
4 slices, three simulated annotators and a deliberately biased, overconfident judge) and
prints a Markdown report with:

* overall agreement, Cohen's kappa, ECE and error rates, each with a row-level
  bootstrap 95% confidence interval (240 rows is not a lot);
* the annotator-vs-annotator kappa, for context: the "human" label is itself a noisy
  majority vote, so a judge's kappa should be read against how well people agree;
* per-slice metrics, so a lenient slice cannot hide behind a good overall number;
* the reliability diagram as a table, and optionally as a PNG (needs the `plots` extra).

Usage::

    python examples/calibration_noisy_judge.py
    python examples/calibration_noisy_judge.py --plot reliability.png
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path
from typing import Any

import numpy as np

from celesta.calibration import CalibrationPair, CalibrationReport, JudgeCalibrator

DATA_PATH = Path(__file__).resolve().parents[1] / "benchmarks" / "data" / "noisy_judge_v1.jsonl"

# The dataset's judge emits scores where >= 0.5 means "pass" and human labels are 0/1.
PASS_THRESHOLD = 0.5
CI_METRICS = ("raw_agreement", "cohens_kappa", "ece", "false_pass_rate", "false_fail_rate")


@dataclass(frozen=True)
class Interval:
    """A point estimate with a percentile bootstrap confidence interval."""

    estimate: float
    low: float
    high: float


@dataclass(frozen=True)
class DemoResult:
    """Everything the demo reports, kept separate from formatting so tests can check it."""

    report: CalibrationReport
    intervals: dict[str, Interval]
    annotator_kappa: dict[str, float]
    n_boot: int


def load_rows(path: Path = DATA_PATH) -> list[dict[str, Any]]:
    """Read the benchmark JSON Lines file."""
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def to_pairs(rows: Sequence[dict[str, Any]]) -> list[CalibrationPair]:
    """Map benchmark rows onto `CalibrationPair` (the fields line up one to one)."""
    return [
        CalibrationPair(
            sample_id=r["sample_id"],
            human_score=r["human_score"],
            judge_score=r["judge_score"],
            judge_confidence=r["judge_confidence"],
            slice_name=r["slice_name"],
        )
        for r in rows
    ]


def annotator_agreement(rows: Sequence[dict[str, Any]]) -> dict[str, float]:
    """Cohen's kappa between each pair of simulated annotators.

    Reuses `JudgeCalibrator` by treating one annotator as "human" and the other as
    "judge", so the kappa is computed exactly as it is for the judge.
    """
    names = sorted(rows[0]["annotator_labels"])
    calibrator = JudgeCalibrator(pass_threshold=PASS_THRESHOLD)
    out: dict[str, float] = {}
    for a, b in combinations(names, 2):
        pairs = [
            CalibrationPair(
                sample_id=r["sample_id"],
                human_score=float(r["annotator_labels"][a]),
                judge_score=float(r["annotator_labels"][b]),
            )
            for r in rows
        ]
        out[f"{a}-{b}"] = calibrator.evaluate(pairs).cohens_kappa
    return out


def bootstrap_intervals(
    pairs: Sequence[CalibrationPair],
    calibrator: JudgeCalibrator,
    n_boot: int = 500,
    seed: int = 20261209,
    level: float = 0.95,
) -> dict[str, Interval]:
    """Row-level percentile bootstrap CIs for the headline calibration metrics."""
    point = calibrator.evaluate(pairs)
    rng = np.random.default_rng(seed)
    n = len(pairs)
    samples: dict[str, list[float]] = {m: [] for m in CI_METRICS}
    for _ in range(n_boot):
        idx = rng.integers(0, n, size=n)
        rep = calibrator.evaluate([pairs[i] for i in idx])
        for m in CI_METRICS:
            samples[m].append(float(getattr(rep, m)))
    alpha = (1.0 - level) / 2.0
    return {
        m: Interval(
            estimate=float(getattr(point, m)),
            low=float(np.quantile(samples[m], alpha)),
            high=float(np.quantile(samples[m], 1.0 - alpha)),
        )
        for m in CI_METRICS
    }


def run(path: Path = DATA_PATH, n_boot: int = 500, seed: int = 20261209) -> DemoResult:
    """Evaluate the judge on the benchmark set and bootstrap the headline metrics."""
    rows = load_rows(path)
    pairs = to_pairs(rows)
    calibrator = JudgeCalibrator(pass_threshold=PASS_THRESHOLD)
    return DemoResult(
        report=calibrator.evaluate(pairs),
        intervals=bootstrap_intervals(pairs, calibrator, n_boot=n_boot, seed=seed),
        annotator_kappa=annotator_agreement(rows),
        n_boot=n_boot,
    )


def format_markdown(result: DemoResult) -> str:
    """Render the demo result as a Markdown report."""
    r = result.report
    iv = result.intervals
    labels = {
        "raw_agreement": "Raw agreement",
        "cohens_kappa": "Cohen's kappa",
        "ece": "ECE (10 bins)",
        "false_pass_rate": "False-pass rate",
        "false_fail_rate": "False-fail rate",
    }
    lines = [
        f"# Judge calibration on noisy_judge_v1 (n={r.sample_count})",
        "",
        f"Verdict: **{'trustworthy' if r.is_trustworthy else 'NOT trustworthy'}** "
        "for gating (kappa >= 0.60, ECE <= 0.12, false-pass <= 15%).",
        "",
        f"| Metric | Estimate | 95% CI (bootstrap, {result.n_boot} resamples) |",
        "|---|---:|---:|",
    ]
    for key, label in labels.items():
        i = iv[key]
        lines.append(f"| {label} | {i.estimate:.3f} | [{i.low:.3f}, {i.high:.3f}] |")
    ceiling = ", ".join(f"{k} {v:.3f}" for k, v in result.annotator_kappa.items())
    lines += [
        "",
        f"For context, annotator-vs-annotator kappa: {ceiling}. The judge is scored "
        "against the majority vote, which is less noisy than any single annotator.",
        "",
        "## Slices",
        "",
        "| Slice | n | Kappa | Mean bias | False-pass | False-fail |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for s in r.slices:
        lines.append(
            f"| {s.slice_name} | {s.sample_count} | {s.cohens_kappa:.3f} | "
            f"{s.mean_bias:+.3f} | {s.false_pass_rate:.1%} | {s.false_fail_rate:.1%} |"
        )
    lines += [
        "",
        "## Reliability diagram",
        "",
        "| Confidence bin | n | Mean confidence | Human pass rate | Gap (pass - conf) |",
        "|---|---:|---:|---:|---:|",
    ]
    last = len(r.reliability_bins) - 1
    for idx, b in enumerate(r.reliability_bins):
        if b.count == 0:
            continue
        gap = b.empirical_accuracy - b.avg_confidence
        close = "]" if idx == last else ")"
        lines.append(
            f"| [{b.bin_lower:.1f}, {b.bin_upper:.1f}{close} | {b.count} | "
            f"{b.avg_confidence:.3f} | {b.empirical_accuracy:.3f} | {gap:+.3f} |"
        )
    lines += ["", "## Warnings", ""]
    lines += [f"- {w}" for w in r.warnings] or ["- none"]
    return "\n".join(lines) + "\n"


def plot_reliability(report: CalibrationReport, out_path: Path) -> None:
    """Save a reliability diagram PNG (requires `pip install celesta[plots]`)."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    bins = [b for b in report.reliability_bins if b.count > 0]
    fig, (ax, ax_hist) = plt.subplots(
        2, 1, figsize=(6.4, 6.0), dpi=160, sharex=True, gridspec_kw={"height_ratios": [3, 1]}
    )
    ax.plot([0, 1], [0, 1], linestyle="--", color="#94a3b8", label="Perfect calibration")
    ax.plot(
        [b.avg_confidence for b in bins],
        [b.empirical_accuracy for b in bins],
        marker="o",
        color="#7c3aed",
        label=f"Judge (ECE = {report.ece:.3f})",
    )
    ax.set_ylabel("Human pass rate")
    ax.set_ylim(0, 1)
    ax.set_title(f"Reliability diagram: noisy_judge_v1 (n = {report.sample_count})")
    ax.legend(loc="upper left", frameon=False)
    ax.grid(alpha=0.25)

    centers = [(b.bin_lower + b.bin_upper) / 2 for b in report.reliability_bins]
    widths = [b.bin_upper - b.bin_lower for b in report.reliability_bins]
    counts = [b.count for b in report.reliability_bins]
    ax_hist.bar(centers, counts, width=widths, color="#c4b5fd", edgecolor="#7c3aed")
    ax_hist.set_xlabel("Judge confidence")
    ax_hist.set_ylabel("Rows")
    ax_hist.set_xlim(0, 1)

    fig.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path)
    plt.close(fig)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--data", type=Path, default=DATA_PATH, help="benchmark JSONL file")
    parser.add_argument("--n-boot", type=int, default=500, help="bootstrap resamples")
    parser.add_argument("--plot", type=Path, default=None, help="write a reliability PNG here")
    args = parser.parse_args(argv)

    result = run(args.data, n_boot=args.n_boot)
    print(format_markdown(result), end="")
    if args.plot is not None:
        plot_reliability(result.report, args.plot)
        print(f"\nReliability diagram written to {args.plot}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
