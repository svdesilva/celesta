"""Generate the playground's sample scenarios and the verdicts real celesta gives them.

Run from the repository root:  python playground/tools/make_samples.py

Every scenario is synthetic: a support agent that summarizes tickets, scored 0 to 1 by a
rubric. The JavaScript port in playground/gate.js is tested against expected.json.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import numpy as np

from celesta.calibration import CalibrationPair, JudgeCalibrator
from celesta.gates import GateThresholds, PromotionGate
from celesta.rubrics import EvalResult

OUT = Path(__file__).resolve().parent.parent / "samples"
N = 160
BUDGETS = {"max_p95_latency_ms": 3000.0, "max_mean_cost_usd": 0.01}
# Ticket categories, assigned round-robin so they do not touch the random draws.
SLICES = ("billing", "login", "refunds", "shipping")


def clip(x: np.ndarray) -> np.ndarray:
    return np.clip(x, 0.0, 1.0)


def scenario(seed: int, shift: float, noise: float, veto_rate: float, latency: float, cost: float):
    r = np.random.default_rng(seed)
    base = clip(r.beta(8, 2, N) * 0.5 + 0.48)
    cand = clip(base + r.normal(shift, noise, N))
    veto = r.random(N) < veto_rate
    cand[veto] = np.minimum(cand[veto], 0.3)
    lat = np.maximum(300, r.normal(latency, latency * 0.25, N))
    cst = np.maximum(0.0005, r.normal(cost, cost * 0.2, N))
    return base, cand, veto, lat, cst


SCENARIOS = {
    "prompt-tweak": dict(
        title="A prompt tweak",
        blurb="Tighter instructions for the ticket summarizer.",
        args=(11, 0.02, 0.05, 0.0, 1900, 0.0042),
    ),
    "cheaper-model": dict(
        title="A cheaper model",
        blurb="Swap to a smaller model to cut cost per ticket by about 60%.",
        args=(23, 0.006, 0.12, 0.0, 1300, 0.0017),
    ),
    "retrieval-bug": dict(
        title="A broken retrieval index",
        blurb="A reindex that silently dropped half the knowledge base.",
        args=(37, -0.09, 0.07, 0.06, 2100, 0.0046),
    ),
    "untrusted-judge": dict(
        title="Scores from an untested judge",
        blurb="Looks like a win, but the LLM judge disagrees with humans.",
        args=(41, 0.03, 0.05, 0.0, 2000, 0.0044),
        calibration=(43, 0.55),
    ),
}


def calibration_pairs(seed: int, noise: float, n: int = 60) -> list[CalibrationPair]:
    r = np.random.default_rng(seed)
    human = clip(r.beta(5, 2, n))
    judge = clip(human + r.normal(0.12, noise * 0.4, n))  # lenient and noisy
    flip = r.random(n) < noise * 0.5
    judge[flip] = clip(1.0 - judge[flip] * 0.6)
    conf = clip(0.55 + r.random(n) * 0.4)
    return [
        CalibrationPair(
            sample_id=f"c{i + 1:03d}",
            human_score=round(float(h), 3),
            judge_score=round(float(j), 3),
            judge_confidence=round(float(c), 3),
        )
        for i, (h, j, c) in enumerate(zip(human, judge, conf, strict=True))
    ]


def result(i: int, score: float, veto: bool, threshold: float) -> EvalResult:
    return EvalResult(
        sample_id=f"t{i + 1:03d}",
        rubric_name="ticket_summary",
        rubric_version="1",
        overall_score=score,
        passed=bool(score >= threshold and not veto),
        veto_triggered=bool(veto),
        confidence=1.0,
        criteria=[],
    )


def main() -> None:
    OUT.mkdir(exist_ok=True)
    expected: dict[str, object] = {}
    index = []
    thresholds = GateThresholds(**BUDGETS)
    for key, spec in SCENARIOS.items():
        base, cand, veto, lat, cst = scenario(*spec["args"])
        base = np.round(base, 3)
        cand = np.round(cand, 3)
        lat = np.round(lat)
        cst = np.round(cst, 5)
        with (OUT / f"{key}.csv").open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(
                [
                    "case_id",
                    "slice",
                    "baseline_score",
                    "candidate_score",
                    "candidate_passed",
                    "candidate_veto",
                    "latency_ms",
                    "cost_usd",
                ]
            )
            for i in range(N):
                passed = cand[i] >= 0.75 and not veto[i]
                w.writerow(
                    [
                        f"t{i + 1:03d}",
                        SLICES[i % len(SLICES)],
                        f"{base[i]:.3f}",
                        f"{cand[i]:.3f}",
                        int(passed),
                        int(veto[i]),
                        int(lat[i]),
                        f"{cst[i]:.5f}",
                    ]
                )
        pairs = None
        if "calibration" in spec:
            pairs = calibration_pairs(*spec["calibration"])
            with (OUT / f"{key}.calibration.csv").open("w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["sample_id", "human_score", "judge_score", "judge_confidence"])
                for p in pairs:
                    w.writerow([p.sample_id, p.human_score, p.judge_score, p.judge_confidence])
        calib = JudgeCalibrator(pass_threshold=0.75).evaluate(pairs) if pairs else None
        decision = PromotionGate(thresholds).evaluate(
            key,
            [result(i, float(s), False, 0.75) for i, s in enumerate(base)],
            [
                result(i, float(s), bool(v), 0.75)
                for i, (s, v) in enumerate(zip(cand, veto, strict=True))
            ],
            calibration=calib,
            candidate_latencies_ms=lat.tolist(),
            candidate_costs_usd=cst.tolist(),
        )
        expected[key] = {
            "verdict": decision.verdict,
            "checks": {c.name: c.passed for c in decision.checks},
            "baseline_mean": decision.bootstrap.baseline_mean,
            "candidate_mean": decision.bootstrap.candidate_mean,
            "ci_low": decision.bootstrap.ci_low,
            "ci_high": decision.bootstrap.ci_high,
            "pass_rate": decision.candidate_pass_rate,
            "veto_rate": decision.candidate_veto_rate,
            "kappa": calib.cohens_kappa if calib else None,
            "ece": calib.ece if calib else None,
        }
        index.append(
            {
                "key": key,
                "title": spec["title"],
                "blurb": spec["blurb"],
                "calibration": pairs is not None,
            }
        )
        print(
            f"{key:16s} {decision.verdict:8s} delta={decision.bootstrap.mean_delta:+.4f} ci=[{decision.bootstrap.ci_low:+.4f},{decision.bootstrap.ci_high:+.4f}]"
        )
    (OUT / "expected.json").write_text(json.dumps(expected, indent=2) + "\n")
    (OUT / "index.json").write_text(
        json.dumps({"budgets": BUDGETS, "scenarios": index}, indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
