"""Model-agnostic LLM-as-judge adapters with lazy optional provider SDKs."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from typing import Any, Protocol, runtime_checkable

from celesta.rubrics import Criterion, EvalSample, JudgeVerdict

__all__ = [
    "AnthropicJudgeBackend",
    "GeminiJudgeBackend",
    "JudgeBackend",
    "LLMJudgeScorer",
    "MockJudgeBackend",
    "OpenAIJudgeBackend",
    "parse_judge_json",
]


@runtime_checkable
class JudgeBackend(Protocol):
    """Protocol for async text-completion backends used by LLMJudgeScorer."""

    async def grade(self, system_prompt: str, user_prompt: str) -> str:
        """Return a JSON string containing score, confidence, and rationale."""
        ...


def _build_judge_prompts(sample: EvalSample, criterion: Criterion) -> tuple[str, str]:
    system_prompt = (
        "You are a strict, calibrated AI evaluation judge. "
        "Respond ONLY with valid JSON: "
        '{"score": <float 0.0-1.0>, "confidence": <float 0.0-1.0>, "rationale": "<brief explanation>"}.'
    )
    ref_block = f"\nReference answer:\n{sample.reference}\n" if sample.reference else ""
    trace_block = ""
    if sample.trace is not None:
        diag = sample.trace.diagnose()
        trace_block = (
            f"\nExecution summary: spans={diag.span_count}, "
            f"critical_path_ms={diag.critical_path_ms:.1f}, "
            f"errors={diag.error_count}, loops={len(diag.loops)}\n"
        )
    user_prompt = (
        f"Criterion: {criterion.name}\n"
        f"Description: {criterion.description or criterion.kind}\n"
        f"Minimum passing score: {criterion.min_score}\n"
        f"\nUser prompt:\n{sample.prompt}\n"
        f"\nModel output:\n{sample.output}\n"
        f"{ref_block}{trace_block}"
    )
    return system_prompt, user_prompt


def parse_judge_json(raw_text: str) -> JudgeVerdict:
    """Extract a JudgeVerdict from raw JSON or markdown-fenced JSON output."""
    cleaned = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    else:
        brace_match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if brace_match:
            cleaned = brace_match.group(0)

    payload = json.loads(cleaned)
    score = float(payload.get("score", 0.0))
    confidence = float(payload.get("confidence", 1.0))
    rationale = str(payload.get("rationale", ""))
    return JudgeVerdict(
        score=min(1.0, max(0.0, score)),
        confidence=min(1.0, max(0.0, confidence)),
        rationale=rationale,
    )


class MockJudgeBackend:
    """Deterministic offline judge backend for CI, unit tests, and reproducible demos."""

    def __init__(
        self,
        fn: Callable[[str, str], JudgeVerdict] | None = None,
        default_score: float = 0.85,
    ) -> None:
        self._fn = fn
        self._default_score = default_score

    async def grade(self, system_prompt: str, user_prompt: str) -> str:
        """Return deterministic JSON judgment without network calls."""
        if self._fn is not None:
            verdict = self._fn(system_prompt, user_prompt)
        else:
            verdict = JudgeVerdict(
                score=self._default_score,
                confidence=0.9,
                rationale="Deterministic mock judge verdict.",
            )
        return verdict.model_dump_json()


class OpenAIJudgeBackend:
    """Async judge backend using the optional `openai` SDK."""

    def __init__(self, model: str = "gpt-4.1-mini", api_key: str | None = None) -> None:
        self.model = model
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")

    async def grade(self, system_prompt: str, user_prompt: str) -> str:
        """Request a structured JSON grade from OpenAI."""
        try:
            from openai import AsyncOpenAI
        except ImportError as exc:
            raise ImportError(
                "Install the `openai` extra to use OpenAIJudgeBackend: pip install 'celesta[openai]'"
            ) from exc

        client = AsyncOpenAI(api_key=self.api_key)
        resp: Any = await client.chat.completions.create(
            model=self.model,
            temperature=0.0,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        )
        return str(resp.choices[0].message.content or "{}")


class AnthropicJudgeBackend:
    """Async judge backend using the optional `anthropic` SDK."""

    def __init__(self, model: str = "claude-3-5-haiku-latest", api_key: str | None = None) -> None:
        self.model = model
        self.api_key = api_key or os.getenv("ANTHROPIC_API_KEY")

    async def grade(self, system_prompt: str, user_prompt: str) -> str:
        """Request a structured JSON grade from Anthropic."""
        try:
            from anthropic import AsyncAnthropic
        except ImportError as exc:
            raise ImportError(
                "Install the `anthropic` extra to use AnthropicJudgeBackend: pip install 'celesta[anthropic]'"
            ) from exc

        client = AsyncAnthropic(api_key=self.api_key)
        resp: Any = await client.messages.create(
            model=self.model,
            max_tokens=512,
            temperature=0.0,
            system=system_prompt,
            messages=[{"role": "user", "content": user_prompt}],
        )
        text_blocks = [b.text for b in resp.content if getattr(b, "type", None) == "text"]
        return "\n".join(text_blocks) or "{}"


class GeminiJudgeBackend:
    """Async judge backend using the optional `google-genai` SDK."""

    def __init__(self, model: str = "gemini-2.5-flash", api_key: str | None = None) -> None:
        self.model = model
        self.api_key = api_key or os.getenv("GEMINI_API_KEY")

    async def grade(self, system_prompt: str, user_prompt: str) -> str:
        """Request a structured JSON grade from Google Gemini."""
        try:
            from google import genai
        except ImportError as exc:
            raise ImportError(
                "Install the `gemini` extra to use GeminiJudgeBackend: pip install 'celesta[gemini]'"
            ) from exc

        client = genai.Client(api_key=self.api_key)
        resp: Any = await client.aio.models.generate_content(
            model=self.model,
            contents=f"{system_prompt}\n\n{user_prompt}",
        )
        return str(getattr(resp, "text", None) or "{}")


class LLMJudgeScorer:
    """CriterionScorer that delegates grading to any JudgeBackend."""

    def __init__(self, backend: JudgeBackend) -> None:
        self.backend = backend

    async def score(self, sample: EvalSample, criterion: Criterion) -> JudgeVerdict:
        """Score a sample against a criterion via the configured LLM backend."""
        sys_prompt, usr_prompt = _build_judge_prompts(sample, criterion)
        raw = await self.backend.grade(sys_prompt, usr_prompt)
        return parse_judge_json(raw)
