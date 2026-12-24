"""Composable, versioned evaluation rubrics with deterministic, trace, and LLM-judge criteria."""

from __future__ import annotations

import asyncio
import json
import math
import re
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

import yaml
from pydantic import BaseModel, Field, model_validator

from celesta.traces import TraceGraph

__all__ = [
    "Criterion",
    "CriterionResult",
    "CriterionScorer",
    "EvalResult",
    "EvalSample",
    "JudgeVerdict",
    "Rubric",
]


class EvalSample(BaseModel):
    """A single evaluation input/output pair with optional execution trace."""

    model_config = {"arbitrary_types_allowed": True}

    sample_id: str
    prompt: str
    output: str
    reference: str | None = None
    trace: TraceGraph | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class JudgeVerdict(BaseModel):
    """Structured score returned by a scorer or LLM judge."""

    score: float = Field(ge=0.0, le=1.0)
    rationale: str = ""
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


@runtime_checkable
class CriterionScorer(Protocol):
    """Protocol implemented by synchronous or asynchronous criterion scorers."""

    def score(
        self, sample: EvalSample, criterion: Criterion
    ) -> JudgeVerdict | Awaitable[JudgeVerdict]:
        """Score a sample against a criterion definition."""
        ...


class Criterion(BaseModel):
    """A single weighted dimension in an evaluation Rubric."""

    name: str
    weight: float = Field(gt=0.0, le=1.0)
    kind: str = "contains_all"
    description: str = ""
    veto: bool = False
    min_score: float = Field(default=0.5, ge=0.0, le=1.0)
    params: dict[str, Any] = Field(default_factory=dict)


class CriterionResult(BaseModel):
    """Evaluated outcome for one criterion on one sample."""

    name: str
    weight: float
    score: float
    passed: bool
    veto_triggered: bool
    rationale: str
    confidence: float = 1.0


class EvalResult(BaseModel):
    """Aggregated evaluation result for an EvalSample."""

    sample_id: str
    rubric_name: str
    rubric_version: str
    overall_score: float
    passed: bool
    veto_triggered: bool
    confidence: float
    criteria: list[CriterionResult]


def _score_exact_match(sample: EvalSample, criterion: Criterion) -> JudgeVerdict:
    expected = criterion.params.get("expected", sample.reference or "")
    case_sensitive = bool(criterion.params.get("case_sensitive", False))
    actual = sample.output.strip()
    target = str(expected).strip()
    if not case_sensitive:
        actual, target = actual.lower(), target.lower()
    matched = actual == target
    return JudgeVerdict(
        score=1.0 if matched else 0.0,
        rationale="Exact match." if matched else f"Expected {target!r}, got {actual[:80]!r}.",
    )


def _score_contains_all(sample: EvalSample, criterion: Criterion) -> JudgeVerdict:
    terms = [str(t) for t in criterion.params.get("terms", [])]
    if not terms:
        return JudgeVerdict(score=1.0, rationale="No required terms specified.")
    case_sensitive = bool(criterion.params.get("case_sensitive", False))
    haystack = sample.output if case_sensitive else sample.output.lower()
    hits = [t for t in terms if (t if case_sensitive else t.lower()) in haystack]
    ratio = len(hits) / len(terms)
    missing = [t for t in terms if t not in hits]
    rationale = (
        "All required terms present."
        if not missing
        else f"Missing {len(missing)}/{len(terms)} terms: {missing}"
    )
    return JudgeVerdict(score=ratio, rationale=rationale)


def _score_regex(sample: EvalSample, criterion: Criterion) -> JudgeVerdict:
    pattern = str(criterion.params.get("pattern", ""))
    invert = bool(criterion.params.get("invert", False))
    found = bool(re.search(pattern, sample.output))
    ok = (not found) if invert else found
    return JudgeVerdict(
        score=1.0 if ok else 0.0,
        rationale=f"Regex {pattern!r} {'absent' if invert else 'matched'}."
        if ok
        else f"Regex check failed for {pattern!r}.",
    )


def _score_json_keys(sample: EvalSample, criterion: Criterion) -> JudgeVerdict:
    required = [str(k) for k in criterion.params.get("required_keys", [])]
    try:
        parsed = json.loads(sample.output)
    except json.JSONDecodeError as exc:
        return JudgeVerdict(score=0.0, rationale=f"Invalid JSON: {exc.msg}")
    if not isinstance(parsed, dict):
        return JudgeVerdict(score=0.0, rationale="JSON output is not an object.")
    if not required:
        return JudgeVerdict(score=1.0, rationale="Valid JSON object.")
    present = [k for k in required if k in parsed]
    missing = [k for k in required if k not in parsed]
    return JudgeVerdict(
        score=len(present) / len(required),
        rationale="All required keys present." if not missing else f"Missing keys: {missing}",
    )


def _score_no_loops(sample: EvalSample, _criterion: Criterion) -> JudgeVerdict:
    if sample.trace is None:
        return JudgeVerdict(
            score=1.0, rationale="No trace attached; loop check skipped.", confidence=0.5
        )
    loops = sample.trace.detect_loops()
    if not loops:
        return JudgeVerdict(score=1.0, rationale="No execution loops detected.")
    return JudgeVerdict(
        score=0.0,
        rationale=f"Detected {len(loops)} execution loop(s): {[loop.pattern for loop in loops]}",
    )


def _score_no_error_spans(sample: EvalSample, _criterion: Criterion) -> JudgeVerdict:
    if sample.trace is None:
        return JudgeVerdict(
            score=1.0, rationale="No trace attached; span error check skipped.", confidence=0.5
        )
    diag = sample.trace.diagnose()
    if diag.error_count == 0 and diag.blocked_count == 0:
        return JudgeVerdict(score=1.0, rationale="Zero error or blocked spans.")
    penalty = min(1.0, (diag.error_count + diag.blocked_count) / max(1, diag.span_count))
    return JudgeVerdict(
        score=max(0.0, 1.0 - penalty),
        rationale=f"Errors={diag.error_count}, blocked={diag.blocked_count} across {diag.span_count} spans.",
    )


def _score_latency_budget(sample: EvalSample, criterion: Criterion) -> JudgeVerdict:
    max_ms = float(criterion.params.get("max_ms", 5000.0))
    if sample.trace is None:
        return JudgeVerdict(
            score=1.0, rationale="No trace attached; latency check skipped.", confidence=0.5
        )
    crit_ms = sample.trace.diagnose().critical_path_ms
    if crit_ms <= max_ms:
        return JudgeVerdict(
            score=1.0, rationale=f"Critical path {crit_ms:.1f}ms <= {max_ms:.1f}ms."
        )
    over_ratio = min(1.0, (crit_ms - max_ms) / max(1.0, max_ms))
    return JudgeVerdict(
        score=max(0.0, 1.0 - over_ratio),
        rationale=f"Critical path {crit_ms:.1f}ms exceeded budget {max_ms:.1f}ms.",
    )


BUILTIN_SCORERS: dict[str, Callable[[EvalSample, Criterion], JudgeVerdict]] = {
    "exact_match": _score_exact_match,
    "contains_all": _score_contains_all,
    "regex": _score_regex,
    "json_keys": _score_json_keys,
    "no_loops": _score_no_loops,
    "no_error_spans": _score_no_error_spans,
    "latency_budget": _score_latency_budget,
}


class Rubric(BaseModel):
    """Versioned, weight-normalized evaluation rubric."""

    name: str
    version: str = "1.0.0"
    pass_threshold: float = Field(default=0.75, ge=0.0, le=1.0)
    criteria: list[Criterion]

    @model_validator(mode="after")
    def _validate_weights(self) -> Rubric:
        if not self.criteria:
            raise ValueError("Rubric must contain at least one criterion.")
        total_weight = sum(c.weight for c in self.criteria)
        if not math.isclose(total_weight, 1.0, abs_tol=1e-5):
            raise ValueError(f"Criterion weights must sum to 1.0, got {total_weight:.6f}.")
        names = [c.name for c in self.criteria]
        if len(set(names)) != len(names):
            raise ValueError("Criterion names within a rubric must be unique.")
        return self

    @classmethod
    def from_yaml(cls, path: str | Path) -> Rubric:
        """Load a Rubric definition from a YAML file."""
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        return cls.model_validate(raw)

    def to_yaml(self, path: str | Path) -> None:
        """Write this Rubric definition to a YAML file."""
        Path(path).write_text(
            yaml.safe_dump(self.model_dump(mode="json"), sort_keys=False),
            encoding="utf-8",
        )

    async def evaluate(
        self,
        sample: EvalSample,
        custom_scorers: dict[
            str,
            CriterionScorer
            | Callable[[EvalSample, Criterion], JudgeVerdict | Awaitable[JudgeVerdict]],
        ]
        | None = None,
    ) -> EvalResult:
        """Evaluate a single sample across all criteria."""
        registry = custom_scorers or {}
        results: list[CriterionResult] = []

        for criterion in self.criteria:
            verdict = await self._run_criterion(sample, criterion, registry)
            crit_passed = verdict.score >= criterion.min_score
            veto_hit = criterion.veto and not crit_passed
            results.append(
                CriterionResult(
                    name=criterion.name,
                    weight=criterion.weight,
                    score=round(verdict.score, 6),
                    passed=crit_passed,
                    veto_triggered=veto_hit,
                    rationale=verdict.rationale,
                    confidence=verdict.confidence,
                )
            )

        weighted_score = sum(r.score * r.weight for r in results)
        weighted_conf = sum(r.confidence * r.weight for r in results)
        any_veto = any(r.veto_triggered for r in results)
        passed = (not any_veto) and (weighted_score >= self.pass_threshold)

        return EvalResult(
            sample_id=sample.sample_id,
            rubric_name=self.name,
            rubric_version=self.version,
            overall_score=round(weighted_score, 6),
            passed=passed,
            veto_triggered=any_veto,
            confidence=round(weighted_conf, 6),
            criteria=results,
        )

    async def _run_criterion(
        self,
        sample: EvalSample,
        criterion: Criterion,
        registry: dict[
            str,
            CriterionScorer
            | Callable[[EvalSample, Criterion], JudgeVerdict | Awaitable[JudgeVerdict]],
        ],
    ) -> JudgeVerdict:
        if criterion.kind in registry:
            scorer = registry[criterion.kind]
            out = (
                scorer.score(sample, criterion)
                if isinstance(scorer, CriterionScorer)
                else scorer(sample, criterion)
            )
            if isinstance(out, Awaitable):
                return await out
            return out
        if criterion.kind in BUILTIN_SCORERS:
            return BUILTIN_SCORERS[criterion.kind](sample, criterion)
        raise KeyError(
            f"Unknown criterion kind {criterion.kind!r} for {criterion.name!r}. "
            f"Pass a custom scorer in custom_scorers."
        )

    async def evaluate_batch(
        self,
        samples: Sequence[EvalSample],
        custom_scorers: dict[
            str,
            CriterionScorer
            | Callable[[EvalSample, Criterion], JudgeVerdict | Awaitable[JudgeVerdict]],
        ]
        | None = None,
        max_concurrency: int = 8,
    ) -> list[EvalResult]:
        """Evaluate multiple samples concurrently with bounded concurrency."""
        sem = asyncio.Semaphore(max(1, max_concurrency))

        async def _eval_one(sample: EvalSample) -> EvalResult:
            async with sem:
                return await self.evaluate(sample, custom_scorers=custom_scorers)

        return list(await asyncio.gather(*(_eval_one(s) for s in samples)))

    def evaluate_sync(
        self,
        sample: EvalSample,
        custom_scorers: dict[
            str,
            CriterionScorer
            | Callable[[EvalSample, Criterion], JudgeVerdict | Awaitable[JudgeVerdict]],
        ]
        | None = None,
    ) -> EvalResult:
        """Synchronous convenience wrapper around evaluate()."""
        return asyncio.run(self.evaluate(sample, custom_scorers=custom_scorers))

    def evaluate_batch_sync(
        self,
        samples: Sequence[EvalSample],
        custom_scorers: dict[
            str,
            CriterionScorer
            | Callable[[EvalSample, Criterion], JudgeVerdict | Awaitable[JudgeVerdict]],
        ]
        | None = None,
        max_concurrency: int = 8,
    ) -> list[EvalResult]:
        """Synchronous convenience wrapper around evaluate_batch()."""
        return asyncio.run(
            self.evaluate_batch(
                samples, custom_scorers=custom_scorers, max_concurrency=max_concurrency
            )
        )
