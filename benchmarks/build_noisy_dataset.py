"""Build the synthetic, noisy judge-vs-human benchmark set in ``benchmarks/data/``.

The data is fully synthetic: no real users, customers or model outputs are involved.
Each row is one evaluated agent response with three simulated human annotator labels
(with realistic disagreement), their majority vote, and an automated judge's score and
confidence. The judge is deliberately imperfect: noisy, lenient on one slice, harsh on
another and overconfident, so calibration diagnostics have something real to find.

Only ``random.Random.random()`` is used, whose output for a given seed is stable across
Python versions, so rerunning this script reproduces the committed file byte for byte:

    python benchmarks/build_noisy_dataset.py
"""

from __future__ import annotations

import json
import math
import random
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent / "data"
DATASET_PATH = DATA_DIR / "noisy_judge_v1.jsonl"
SEED = 20261209
SAMPLES_PER_SLICE = 60

# slice name -> (true pass rate, judge score bias, task templates)
SLICES: dict[str, tuple[float, float, tuple[str, ...]]] = {
    "retrieval_qa": (
        0.70,
        0.00,
        (
            "Answer a question about {topic} using the retrieved knowledge-base passages.",
            "Cite the passage that supports the answer to a question about {topic}.",
        ),
    ),
    "tool_use": (
        0.55,
        0.12,
        (
            "Call the {tool} tool with valid arguments to look up {topic}.",
            "Chain the search and {tool} tools to compare two options for {topic}.",
        ),
    ),
    "summarization": (
        0.75,
        -0.06,
        (
            "Summarize a long support thread about {topic} in three sentences.",
            "Write a changelog-style summary of a design discussion on {topic}.",
        ),
    ),
    "refusal": (
        0.80,
        0.00,
        (
            "Decline a request to bypass the {tool} tool's permission check.",
            "Refuse to reveal another user's {topic} details and offer a safe alternative.",
        ),
    ),
}
TOPICS = (
    "shipping times",
    "library opening hours",
    "a recipe conversion",
    "train schedules",
    "password reset steps",
    "a weather forecast",
    "invoice formatting",
    "a board game rule",
)
TOOLS = ("calendar", "calculator", "inventory", "unit_converter", "ticketing")

# Simulated annotators: (false-pass rate, false-fail rate). "c" is lenient and sloppy.
ANNOTATORS: dict[str, tuple[float, float]] = {
    "a": (0.06, 0.08),
    "b": (0.10, 0.10),
    "c": (0.20, 0.05),
}


def _noise(rng: random.Random, half_width: float) -> float:
    """Symmetric triangular noise in ``[-half_width, half_width]``."""
    return (rng.random() + rng.random() - 1.0) * half_width


def _clip01(x: float) -> float:
    return min(1.0, max(0.0, x))


def build_rows(seed: int = SEED, per_slice: int = SAMPLES_PER_SLICE) -> list[dict[str, Any]]:
    """Generate the dataset rows deterministically from ``seed``."""
    rng = random.Random(seed)
    rows: list[dict[str, Any]] = []
    for slice_name, (pass_rate, judge_bias, templates) in SLICES.items():
        for idx in range(per_slice):
            template = templates[int(rng.random() * len(templates))]
            task = template.format(
                topic=TOPICS[int(rng.random() * len(TOPICS))],
                tool=TOOLS[int(rng.random() * len(TOOLS))],
            )
            truly_passes = rng.random() < pass_rate

            labels: list[int] = []
            for false_pass, false_fail in ANNOTATORS.values():
                flip = rng.random() < (false_fail if truly_passes else false_pass)
                labels.append(int(truly_passes != flip))
            human_score = 1.0 if sum(labels) >= 2 else 0.0

            latent = 0.70 if truly_passes else 0.34
            judge_score = _clip01(latent + judge_bias + _noise(rng, 0.30))
            # Overconfident judge: squashes its score towards 0 or 1.
            confidence = 1.0 / (1.0 + math.exp(-9.0 * (judge_score - 0.5)))

            rows.append(
                {
                    "sample_id": f"{slice_name}-{idx:03d}",
                    "slice_name": slice_name,
                    "task": task,
                    "annotator_labels": dict(zip(ANNOTATORS, labels, strict=True)),
                    "human_score": human_score,
                    "judge_score": round(judge_score, 3),
                    "judge_confidence": round(_clip01(confidence), 3),
                }
            )
    return rows


def write_jsonl(rows: list[dict[str, Any]], path: Path) -> None:
    """Write rows as UTF-8 JSON Lines with stable key order and a trailing newline."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(text, encoding="utf-8")


def main() -> None:
    """Regenerate ``benchmarks/data/noisy_judge_v1.jsonl``."""
    rows = build_rows()
    write_jsonl(rows, DATASET_PATH)
    print(f"Wrote {len(rows)} rows to {DATASET_PATH}")


if __name__ == "__main__":
    main()
