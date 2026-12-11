"""Reproducible benchmarks and visual plots for celesta.

Run ``python benchmarks/run_benchmarks.py`` to regenerate ``results.json`` and the plots in
``docs/assets/``. Run it with ``--check`` to recompute everything without touching the
committed files and exit 1 if any metric drifted from ``results.json``; CI does this on
every push and pull request.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

from celesta.calibration import CalibrationPair, JudgeCalibrator
from celesta.gates import ModelCandidate, SPRTTest, pareto_frontier

ASSETS_DIR = Path(__file__).resolve().parent.parent / "docs" / "assets"
RESULTS_PATH = Path(__file__).resolve().parent / "results.json"
DEFAULT_TOLERANCE = 1e-5


def _pyplot() -> Any:
    """Import pyplot lazily with a headless backend, so the drift check logic needs no plots."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    return plt


def benchmark_sprt_vs_fixed(seed: int = 42, assets_dir: Path = ASSETS_DIR) -> dict[str, float]:
    """Compare sample efficiency of SPRT sequential gating vs fixed N=200 trials."""
    plt = _pyplot()
    rng = np.random.default_rng(seed)
    sprt = SPRTTest(p0=0.75, p1=0.88, alpha=0.05, beta=0.10)

    scenarios = {
        "Regression (p=0.62)": 0.62,
        "Baseline (p=0.75)": 0.75,
        "Strong Lift (p=0.91)": 0.91,
    }
    avg_samples: dict[str, float] = {}
    decision_accuracy: dict[str, float] = {}

    fig, ax = plt.subplots(figsize=(8.4, 4.4), dpi=160)
    colors = {
        "Regression (p=0.62)": "#e11d48",
        "Baseline (p=0.75)": "#64748b",
        "Strong Lift (p=0.91)": "#7c3aed",
    }

    for label, true_p in scenarios.items():
        stop_counts: list[int] = []
        correct = 0
        sample_trajectory: list[float] = []

        for _trial in range(250):
            stream = (rng.random(200) < true_p).tolist()
            res = sprt.evaluate(stream)
            stop_counts.append(res.n_samples)
            expected_hit = (
                (label.startswith("Regression") and res.status == "reject")
                or (label.startswith("Baseline") and res.status in {"reject", "continue"})
                or (label.startswith("Strong") and res.status == "promote")
            )
            if expected_hit:
                correct += 1

            if not sample_trajectory and expected_hit and res.n_samples >= 10:
                llr = 0.0
                step_p = np.log(sprt.p1 / sprt.p0)
                step_f = np.log((1.0 - sprt.p1) / (1.0 - sprt.p0))
                for ok in stream[:80]:
                    llr += float(step_p if ok else step_f)
                    sample_trajectory.append(llr)
                    if llr >= sprt.upper_bound or llr <= sprt.lower_bound:
                        break

        avg_samples[label] = round(float(np.mean(stop_counts)), 1)
        decision_accuracy[label] = round(correct / 250.0, 3)
        ax.plot(
            range(1, len(sample_trajectory) + 1),
            sample_trajectory,
            label=f"{label} (avg stop N={avg_samples[label]})",
            linewidth=2.2,
            color=colors[label],
        )

    ax.axhline(
        sprt.upper_bound,
        linestyle="--",
        color="#10b981",
        linewidth=1.4,
        label=f"Promote bound (+{sprt.upper_bound:.2f})",
    )
    ax.axhline(
        sprt.lower_bound,
        linestyle="--",
        color="#f43f5e",
        linewidth=1.4,
        label=f"Reject bound ({sprt.lower_bound:.2f})",
    )
    ax.axhline(0.0, linestyle=":", color="#94a3b8", linewidth=1.0)
    ax.set_title(
        "Sequential Rollout Gating (SPRT) vs. Fixed N=200 Horizon", fontsize=12, fontweight="bold"
    )
    ax.set_xlabel("Evaluated Canary Samples")
    ax.set_ylabel("Cumulative Log-Likelihood Ratio")
    ax.legend(frameon=True, fontsize=8.5, loc="best")
    ax.grid(alpha=0.25)
    fig.tight_layout()
    fig.savefig(assets_dir / "sprt_stopping.png")
    plt.close(fig)

    return {f"{k} avg_n": v for k, v in avg_samples.items()} | {
        f"{k} acc": v for k, v in decision_accuracy.items()
    }


def benchmark_calibration_and_pareto(
    seed: int = 42, assets_dir: Path = ASSETS_DIR
) -> dict[str, float]:
    """Generate reliability diagram and quality-latency-cost Pareto plot."""
    plt = _pyplot()
    rng = np.random.default_rng(seed)
    n = 500
    true_probs = rng.uniform(0.10, 0.95, size=n)
    human_outcomes = (rng.random(n) < true_probs).astype(float)

    # Uncalibrated overconfident judge vs calibrated judge
    uncal_pairs = [
        CalibrationPair(
            sample_id=f"u-{i}",
            human_score=float(human_outcomes[i]),
            judge_score=float(np.clip(true_probs[i] + 0.22, 0.0, 1.0)),
            judge_confidence=float(np.clip(0.55 + 0.40 * true_probs[i], 0.0, 1.0)),
        )
        for i in range(n)
    ]
    cal_pairs = [
        CalibrationPair(
            sample_id=f"c-{i}",
            human_score=float(human_outcomes[i]),
            judge_score=float(np.clip(true_probs[i] + rng.normal(0, 0.04), 0.0, 1.0)),
            judge_confidence=float(np.clip(true_probs[i] + rng.normal(0, 0.03), 0.0, 1.0)),
        )
        for i in range(n)
    ]

    calibrator = JudgeCalibrator(pass_threshold=0.5, n_bins=6)
    uncal_rep = calibrator.evaluate(uncal_pairs)
    cal_rep = calibrator.evaluate(cal_pairs)

    candidates = [
        ModelCandidate(
            name="tiny-fast", quality_score=0.77, p95_latency_ms=340, cost_per_task_usd=0.0015
        ),
        ModelCandidate(
            name="mini-balanced", quality_score=0.87, p95_latency_ms=620, cost_per_task_usd=0.0040
        ),
        ModelCandidate(
            name="frontier-tuned", quality_score=0.94, p95_latency_ms=1120, cost_per_task_usd=0.0110
        ),
        ModelCandidate(
            name="legacy-heavy", quality_score=0.84, p95_latency_ms=1450, cost_per_task_usd=0.0180
        ),
        ModelCandidate(
            name="unprompted-xl", quality_score=0.89, p95_latency_ms=1680, cost_per_task_usd=0.0220
        ),
    ]
    pareto = pareto_frontier(candidates)

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.2, 4.4), dpi=160)

    # Left: Reliability Diagram
    cal_x = [b.avg_confidence for b in cal_rep.reliability_bins if b.count > 0]
    cal_y = [b.empirical_accuracy for b in cal_rep.reliability_bins if b.count > 0]
    uncal_x = [b.avg_confidence for b in uncal_rep.reliability_bins if b.count > 0]
    uncal_y = [b.empirical_accuracy for b in uncal_rep.reliability_bins if b.count > 0]

    ax1.plot([0, 1], [0, 1], "--", color="#94a3b8", label="Perfect calibration")
    ax1.plot(
        cal_x,
        cal_y,
        "o-",
        color="#7c3aed",
        linewidth=2,
        label=f"Calibrated (ECE={cal_rep.ece:.3f})",
    )
    ax1.plot(
        uncal_x,
        uncal_y,
        "s--",
        color="#e11d48",
        linewidth=2,
        label=f"Overconfident (ECE={uncal_rep.ece:.3f})",
    )
    ax1.set_title("LLM Judge Reliability Diagram", fontsize=11, fontweight="bold")
    ax1.set_xlabel("Judge Confidence")
    ax1.set_ylabel("Empirical Human Pass Rate")
    ax1.legend(fontsize=8.5, loc="upper left")
    ax1.grid(alpha=0.25)

    # Right: Pareto Frontier
    for pt in pareto:
        c = pt.candidate
        color = "#10b981" if pt.is_pareto_optimal else "#94a3b8"
        marker = "D" if pt.is_pareto_optimal else "o"
        size = 90 + c.cost_per_task_usd * 4500
        ax2.scatter(
            c.p95_latency_ms,
            c.quality_score,
            s=size,
            color=color,
            marker=marker,
            alpha=0.9,
            edgecolors="#1e293b",
        )
        ax2.annotate(
            f"{c.name}\n(${c.cost_per_task_usd:.4f})",
            (c.p95_latency_ms, c.quality_score),
            textcoords="offset points",
            xytext=(6, 6),
            fontsize=8,
        )

    front_pts = sorted(
        (p.candidate for p in pareto if p.is_pareto_optimal), key=lambda c: c.p95_latency_ms
    )
    ax2.plot(
        [c.p95_latency_ms for c in front_pts],
        [c.quality_score for c in front_pts],
        "--",
        color="#10b981",
        linewidth=1.6,
        label="Pareto frontier",
    )
    ax2.set_title("Quality vs. P95 Latency & Cost Frontier", fontsize=11, fontweight="bold")
    ax2.set_xlabel("P95 Latency (ms)")
    ax2.set_ylabel("Rubric Quality Score")
    ax2.set_ylim(0.72, 0.98)
    ax2.set_xlim(200, 1950)
    ax2.legend(fontsize=8.5, loc="lower right")
    ax2.grid(alpha=0.25)

    fig.tight_layout()
    fig.savefig(assets_dir / "pareto_calibration.png")
    plt.close(fig)

    return {
        "calibrated_ece": cal_rep.ece,
        "overconfident_ece": uncal_rep.ece,
        "pareto_optimal_count": float(sum(1 for p in pareto if p.is_pareto_optimal)),
    }


def run_all(assets_dir: Path = ASSETS_DIR) -> dict[str, dict[str, float]]:
    """Run every benchmark, writing plots into ``assets_dir``, and return the metrics."""
    assets_dir.mkdir(parents=True, exist_ok=True)
    return {
        "sprt": benchmark_sprt_vs_fixed(assets_dir=assets_dir),
        "calibration_and_pareto": benchmark_calibration_and_pareto(assets_dir=assets_dir),
    }


def compare_results(
    expected: dict[str, Any], actual: dict[str, Any], tolerance: float = DEFAULT_TOLERANCE
) -> list[str]:
    """Describe every difference between two results dicts; an empty list means no drift.

    Numbers match when they are within ``tolerance`` of each other (absolute), which absorbs
    last-digit float noise across platforms but not a real change in a metric. Missing or
    extra keys at any level always count as drift.
    """
    drift: list[str] = []

    def walk(exp: Any, act: Any, path: str) -> None:
        if isinstance(exp, dict) and isinstance(act, dict):
            for key in sorted(exp.keys() - act.keys()):
                drift.append(f"{path}{key}: missing from the rerun")
            for key in sorted(act.keys() - exp.keys()):
                drift.append(f"{path}{key}: new in the rerun, not in results.json")
            for key in sorted(exp.keys() & act.keys()):
                walk(exp[key], act[key], f"{path}{key}.")
            return
        name = path.rstrip(".")
        numeric = (int, float)
        if (
            isinstance(exp, numeric)
            and isinstance(act, numeric)
            and not isinstance(exp, bool)
            and not isinstance(act, bool)
        ):
            if not math.isclose(exp, act, rel_tol=0.0, abs_tol=tolerance):
                drift.append(f"{name}: committed {exp!r}, rerun {act!r}")
        elif exp != act:
            drift.append(f"{name}: committed {exp!r}, rerun {act!r}")

    walk(expected, actual, "")
    return drift


def main(argv: list[str] | None = None) -> int:
    """Run all benchmarks and save results + charts, or verify them with ``--check``."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument(
        "--check",
        action="store_true",
        help="do not write; exit 1 if the rerun drifts from the committed results.json",
    )
    parser.add_argument(
        "--tolerance",
        type=float,
        default=DEFAULT_TOLERANCE,
        help=f"absolute tolerance per metric in --check mode (default: {DEFAULT_TOLERANCE})",
    )
    args = parser.parse_args(argv)

    if args.check:
        with tempfile.TemporaryDirectory() as scratch:
            summary = run_all(Path(scratch))
        if not RESULTS_PATH.exists():
            print(f"{RESULTS_PATH.name} is missing. Rerun without --check.")
            return 1
        committed = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))
        drift = compare_results(committed, summary, args.tolerance)
        if drift:
            print(f"{RESULTS_PATH.name} drifted from a fresh benchmark run:")
            for line in drift:
                print(f"  - {line}")
            print(
                "If the change is intended, rerun `python benchmarks/run_benchmarks.py` and "
                "commit results.json, the plots and any numbers quoted in docs/benchmarks.md."
            )
            return 1
        print(f"{RESULTS_PATH.name} matches a fresh benchmark run (tolerance {args.tolerance}).")
        return 0

    summary = run_all()
    RESULTS_PATH.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
