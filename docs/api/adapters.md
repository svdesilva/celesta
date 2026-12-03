# `celesta.adapters`

Use an LLM as a judge for rubric criteria that string checks cannot score. A
`JudgeBackend` is anything with an async `grade(system_prompt, user_prompt) -> str` that
returns JSON with `score`, `confidence` and `rationale`. `LLMJudgeScorer` wraps a backend
so it can be passed to `Rubric.evaluate` as a custom scorer. Provider SDKs are optional
and imported only when a backend is first used.

## Usage

```python
from celesta import (
    Criterion,
    EvalSample,
    JudgeVerdict,
    LLMJudgeScorer,
    MockJudgeBackend,
    Rubric,
    parse_judge_json,
)


# An offline, deterministic judge: no network, safe for CI and docs.
def fake_judge(system_prompt: str, user_prompt: str) -> JudgeVerdict:
    grounded = "password" in user_prompt.lower()
    return JudgeVerdict(
        score=0.9 if grounded else 0.2,
        confidence=0.8,
        rationale="Mentions the reported issue." if grounded else "Off-topic.",
    )


judge = LLMJudgeScorer(MockJudgeBackend(fn=fake_judge))
rubric = Rubric(
    name="faithfulness",
    criteria=[
        Criterion(
            name="faithful",
            weight=1.0,
            kind="llm_judge",
            min_score=0.7,
            description="Summary only states facts present in the ticket.",
        ),
    ],
)

sample = EvalSample(
    sample_id="s1",
    prompt="Summarize ticket #42",
    output="The customer cannot reset their password.",
)
result = rubric.evaluate_sync(sample, custom_scorers={"llm_judge": judge})
assert result.passed
assert result.criteria[0].confidence == 0.8

# Judges often wrap JSON in prose or a Markdown fence; parse_judge_json handles both
# and clamps score and confidence into [0, 1].
fence = "`" * 3
raw = f'Sure!\n{fence}json\n{{"score": 1.4, "rationale": "ok"}}\n{fence}'
verdict = parse_judge_json(raw)
assert verdict.score == 1.0 and verdict.confidence == 1.0
```

To use a hosted model, install its extra and swap the backend; the rest of the code is
unchanged. Constructing a backend does not import the SDK or call the network.

```python
from celesta import AnthropicJudgeBackend, LLMJudgeScorer

judge = LLMJudgeScorer(AnthropicJudgeBackend())  # API key from ANTHROPIC_API_KEY
```

## Backends

| Backend | Extra | Default model | API key env var |
|---|---|---|---|
| `MockJudgeBackend` | none | n/a (fixed or custom verdict) | none |
| `OpenAIJudgeBackend` | `pip install 'celesta[openai]'` | `gpt-4.1-mini` | `OPENAI_API_KEY` |
| `AnthropicJudgeBackend` | `pip install 'celesta[anthropic]'` | `claude-3-5-haiku-latest` | `ANTHROPIC_API_KEY` |
| `GeminiJudgeBackend` | `pip install 'celesta[gemini]'` | `gemini-2.5-flash` | `GEMINI_API_KEY` |

The OpenAI and Anthropic backends request temperature 0; OpenAI also requests JSON mode. The judge
prompt includes the criterion, the sample's prompt, output and reference, and, when a
trace is attached, a one-line execution summary (span count, critical path, errors, loops).

## Reference

::: celesta.adapters
    options:
      members_order: source
      show_root_heading: false
