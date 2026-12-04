"""Offline tests for celesta.adapters provider backends.

Every provider SDK is replaced with a fake module in ``sys.modules`` so these tests
never import the real SDKs and never touch the network.
"""

from __future__ import annotations

import sys
import types
from typing import Any

import pytest

from celesta.adapters import (
    AnthropicJudgeBackend,
    GeminiJudgeBackend,
    JudgeBackend,
    LLMJudgeScorer,
    MockJudgeBackend,
    OpenAIJudgeBackend,
    _build_judge_prompts,
    parse_judge_json,
)
from celesta.rubrics import Criterion, EvalSample

# ---------------------------------------------------------------------------
# Fake provider SDKs
# ---------------------------------------------------------------------------


class _Recorder:
    """Collects constructor and request kwargs so tests can assert on them."""

    def __init__(self) -> None:
        self.client_kwargs: dict[str, Any] = {}
        self.request_kwargs: dict[str, Any] = {}


def _fake_openai(recorder: _Recorder, content: str | None) -> types.ModuleType:
    class _Completions:
        async def create(self, **kwargs: Any) -> Any:
            recorder.request_kwargs = kwargs
            message = types.SimpleNamespace(content=content)
            return types.SimpleNamespace(choices=[types.SimpleNamespace(message=message)])

    class AsyncOpenAI:
        def __init__(self, **kwargs: Any) -> None:
            recorder.client_kwargs = kwargs
            self.chat = types.SimpleNamespace(completions=_Completions())

    module = types.ModuleType("openai")
    module.AsyncOpenAI = AsyncOpenAI  # type: ignore[attr-defined]
    return module


def _fake_anthropic(recorder: _Recorder, blocks: list[Any]) -> types.ModuleType:
    class _Messages:
        async def create(self, **kwargs: Any) -> Any:
            recorder.request_kwargs = kwargs
            return types.SimpleNamespace(content=blocks)

    class AsyncAnthropic:
        def __init__(self, **kwargs: Any) -> None:
            recorder.client_kwargs = kwargs
            self.messages = _Messages()

    module = types.ModuleType("anthropic")
    module.AsyncAnthropic = AsyncAnthropic  # type: ignore[attr-defined]
    return module


def _fake_google(recorder: _Recorder, text: str | None) -> tuple[types.ModuleType, Any]:
    class _Models:
        async def generate_content(self, **kwargs: Any) -> Any:
            recorder.request_kwargs = kwargs
            return types.SimpleNamespace(text=text)

    class Client:
        def __init__(self, **kwargs: Any) -> None:
            recorder.client_kwargs = kwargs
            self.aio = types.SimpleNamespace(models=_Models())

    genai = types.ModuleType("google.genai")
    genai.Client = Client  # type: ignore[attr-defined]
    google = types.ModuleType("google")
    google.genai = genai  # type: ignore[attr-defined]
    return google, genai


_VERDICT_JSON = '{"score": 0.8, "confidence": 0.7, "rationale": "ok"}'


@pytest.fixture
def recorder() -> _Recorder:
    return _Recorder()


# ---------------------------------------------------------------------------
# OpenAI
# ---------------------------------------------------------------------------


async def test_openai_backend_sends_json_mode_request(
    monkeypatch: pytest.MonkeyPatch, recorder: _Recorder
) -> None:
    monkeypatch.setitem(sys.modules, "openai", _fake_openai(recorder, _VERDICT_JSON))
    backend = OpenAIJudgeBackend(model="test-model", api_key="sk-test")

    raw = await backend.grade("SYS", "USER")

    assert raw == _VERDICT_JSON
    assert recorder.client_kwargs == {"api_key": "sk-test"}
    assert recorder.request_kwargs["model"] == "test-model"
    assert recorder.request_kwargs["temperature"] == 0.0
    assert recorder.request_kwargs["response_format"] == {"type": "json_object"}
    assert recorder.request_kwargs["messages"] == [
        {"role": "system", "content": "SYS"},
        {"role": "user", "content": "USER"},
    ]


async def test_openai_backend_empty_content_falls_back_to_empty_json(
    monkeypatch: pytest.MonkeyPatch, recorder: _Recorder
) -> None:
    monkeypatch.setitem(sys.modules, "openai", _fake_openai(recorder, None))
    assert await OpenAIJudgeBackend(api_key="k").grade("s", "u") == "{}"


def test_openai_backend_reads_api_key_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "env-key")
    assert OpenAIJudgeBackend().api_key == "env-key"
    assert OpenAIJudgeBackend(api_key="explicit").api_key == "explicit"


async def test_openai_backend_missing_sdk_raises_helpful_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "openai", None)
    with pytest.raises(ImportError, match=r"celesta\[openai\]"):
        await OpenAIJudgeBackend(api_key="k").grade("s", "u")


# ---------------------------------------------------------------------------
# Anthropic
# ---------------------------------------------------------------------------


async def test_anthropic_backend_joins_only_text_blocks(
    monkeypatch: pytest.MonkeyPatch, recorder: _Recorder
) -> None:
    blocks = [
        types.SimpleNamespace(type="text", text='{"score": 0.6,'),
        types.SimpleNamespace(type="tool_use", text="ignored"),
        types.SimpleNamespace(type="text", text='"rationale": "fine"}'),
    ]
    monkeypatch.setitem(sys.modules, "anthropic", _fake_anthropic(recorder, blocks))
    backend = AnthropicJudgeBackend(model="test-model", api_key="ak-test")

    raw = await backend.grade("SYS", "USER")

    assert raw == '{"score": 0.6,\n"rationale": "fine"}'
    assert parse_judge_json(raw).score == pytest.approx(0.6)
    assert recorder.client_kwargs == {"api_key": "ak-test"}
    assert recorder.request_kwargs["model"] == "test-model"
    assert recorder.request_kwargs["system"] == "SYS"
    assert recorder.request_kwargs["temperature"] == 0.0
    assert recorder.request_kwargs["max_tokens"] == 512
    assert recorder.request_kwargs["messages"] == [{"role": "user", "content": "USER"}]


async def test_anthropic_backend_no_text_blocks_returns_empty_json(
    monkeypatch: pytest.MonkeyPatch, recorder: _Recorder
) -> None:
    monkeypatch.setitem(sys.modules, "anthropic", _fake_anthropic(recorder, []))
    assert await AnthropicJudgeBackend(api_key="k").grade("s", "u") == "{}"


def test_anthropic_backend_reads_api_key_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "env-key")
    assert AnthropicJudgeBackend().api_key == "env-key"


async def test_anthropic_backend_missing_sdk_raises_helpful_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "anthropic", None)
    with pytest.raises(ImportError, match=r"celesta\[anthropic\]"):
        await AnthropicJudgeBackend(api_key="k").grade("s", "u")


# ---------------------------------------------------------------------------
# Gemini
# ---------------------------------------------------------------------------


async def test_gemini_backend_concatenates_prompts(
    monkeypatch: pytest.MonkeyPatch, recorder: _Recorder
) -> None:
    google, genai = _fake_google(recorder, _VERDICT_JSON)
    monkeypatch.setitem(sys.modules, "google", google)
    monkeypatch.setitem(sys.modules, "google.genai", genai)
    backend = GeminiJudgeBackend(model="test-model", api_key="gk-test")

    raw = await backend.grade("SYS", "USER")

    assert raw == _VERDICT_JSON
    assert recorder.client_kwargs == {"api_key": "gk-test"}
    assert recorder.request_kwargs == {"model": "test-model", "contents": "SYS\n\nUSER"}


async def test_gemini_backend_empty_text_returns_empty_json(
    monkeypatch: pytest.MonkeyPatch, recorder: _Recorder
) -> None:
    google, genai = _fake_google(recorder, None)
    monkeypatch.setitem(sys.modules, "google", google)
    monkeypatch.setitem(sys.modules, "google.genai", genai)
    assert await GeminiJudgeBackend(api_key="k").grade("s", "u") == "{}"


def test_gemini_backend_reads_api_key_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "env-key")
    assert GeminiJudgeBackend().api_key == "env-key"


async def test_gemini_backend_missing_sdk_raises_helpful_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "google", None)
    monkeypatch.delitem(sys.modules, "google.genai", raising=False)
    with pytest.raises(ImportError, match=r"celesta\[gemini\]"):
        await GeminiJudgeBackend(api_key="k").grade("s", "u")


# ---------------------------------------------------------------------------
# Backends end to end through LLMJudgeScorer
# ---------------------------------------------------------------------------


async def test_llm_judge_scorer_with_mocked_openai_backend(
    monkeypatch: pytest.MonkeyPatch, recorder: _Recorder
) -> None:
    fenced = '```json\n{"score": 1.4, "confidence": -0.2, "rationale": "clamped"}\n```'
    monkeypatch.setitem(sys.modules, "openai", _fake_openai(recorder, fenced))
    scorer = LLMJudgeScorer(OpenAIJudgeBackend(api_key="k"))
    criterion = Criterion(name="accuracy", weight=1.0, kind="llm_judge", description="Is it right?")
    sample = EvalSample(sample_id="s1", prompt="2+2?", output="4", reference="4")

    verdict = await scorer.score(sample, criterion)

    assert verdict.score == 1.0
    assert verdict.confidence == 0.0
    assert verdict.rationale == "clamped"
    user_prompt = recorder.request_kwargs["messages"][1]["content"]
    assert "Criterion: accuracy" in user_prompt
    assert "Reference answer:\n4" in user_prompt


def test_backends_satisfy_judge_backend_protocol() -> None:
    for backend in (
        MockJudgeBackend(),
        OpenAIJudgeBackend(api_key="k"),
        AnthropicJudgeBackend(api_key="k"),
        GeminiJudgeBackend(api_key="k"),
    ):
        assert isinstance(backend, JudgeBackend)


# ---------------------------------------------------------------------------
# Prompt building and JSON parsing edge cases
# ---------------------------------------------------------------------------


def test_build_judge_prompts_without_reference_or_trace_uses_kind() -> None:
    criterion = Criterion(name="tone", weight=1.0, kind="llm_judge", min_score=0.5)
    sample = EvalSample(sample_id="s", prompt="Hi", output="Hello")

    system_prompt, user_prompt = _build_judge_prompts(sample, criterion)

    assert "valid JSON" in system_prompt
    assert "Description: llm_judge" in user_prompt
    assert "Minimum passing score: 0.5" in user_prompt
    assert "Reference answer" not in user_prompt
    assert "Execution summary" not in user_prompt


def test_parse_judge_json_extracts_braces_from_prose() -> None:
    verdict = parse_judge_json('Sure! Here you go: {"score": 0.3, "rationale": "meh"} Thanks.')
    assert verdict.score == pytest.approx(0.3)
    assert verdict.confidence == 1.0
    assert verdict.rationale == "meh"


def test_parse_judge_json_defaults_for_empty_object() -> None:
    verdict = parse_judge_json("{}")
    assert verdict.score == 0.0
    assert verdict.confidence == 1.0
    assert verdict.rationale == ""


def test_parse_judge_json_rejects_non_json() -> None:
    with pytest.raises(ValueError):
        parse_judge_json("no json here")


async def test_mock_backend_default_score() -> None:
    raw = await MockJudgeBackend(default_score=0.42).grade("s", "u")
    verdict = parse_judge_json(raw)
    assert verdict.score == pytest.approx(0.42)
    assert verdict.confidence == pytest.approx(0.9)
