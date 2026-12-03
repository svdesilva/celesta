# `celesta.rubrics`

A `Rubric` is a versioned set of weighted criteria. Each criterion is scored in
`[0, 1]` by a built-in scorer or by one you pass in; the rubric combines them into a
weighted overall score, a pass/fail against `pass_threshold`, and a hard fail if any
`veto` criterion falls below its `min_score`.

## Usage

```python
from celesta import Criterion, EvalSample, JudgeVerdict, Rubric

rubric = Rubric(
    name="ticket-summary",
    version="1.2.0",
    pass_threshold=0.75,
    criteria=[
        Criterion(
            name="valid_json",
            weight=0.4,
            kind="json_keys",
            veto=True,
            params={"required_keys": ["summary", "priority"]},
        ),
        Criterion(
            name="mentions_customer",
            weight=0.3,
            kind="contains_all",
            params={"terms": ["customer"]},
        ),
        Criterion(name="concise", weight=0.3, kind="short_enough"),
    ],
)


def short_enough(sample: EvalSample, criterion: Criterion) -> JudgeVerdict:
    ok = len(sample.output) <= 200
    return JudgeVerdict(score=1.0 if ok else 0.0, rationale=f"{len(sample.output)} chars")


sample = EvalSample(
    sample_id="s1",
    prompt="Summarize ticket #42",
    output='{"summary": "The customer cannot reset a password.", "priority": "high"}',
)
result = rubric.evaluate_sync(sample, custom_scorers={"short_enough": short_enough})

assert result.passed and not result.veto_triggered
assert result.overall_score == 1.0

broken = sample.model_copy(update={"sample_id": "s2", "output": "not json"})
assert rubric.evaluate_sync(broken, custom_scorers={"short_enough": short_enough}).veto_triggered
```

Weights must sum to 1.0 and criterion names must be unique; both are checked when the
rubric is built. `Rubric.from_yaml` and `Rubric.to_yaml` round-trip the same structure,
and `evaluate_batch` / `evaluate_batch_sync` score many samples with bounded concurrency.

## Built-in criterion kinds

| `kind` | `params` | Scores |
|---|---|---|
| `exact_match` | `expected` (defaults to `sample.reference`), `case_sensitive` | 1 or 0 |
| `contains_all` | `terms`, `case_sensitive` | fraction of terms present |
| `regex` | `pattern`, `invert` | 1 or 0 |
| `json_keys` | `required_keys` | 0 if invalid JSON, else fraction of keys present |
| `no_loops` | none | 0 if the attached trace has a loop |
| `no_error_spans` | none | 1 minus the share of error or blocked spans |
| `latency_budget` | `max_ms` (default 5000) | 1 within budget, decaying linearly to 0 at 2x |

The trace-based kinds return a score of 1 with confidence 0.5 when no trace is attached.
For LLM-judged criteria, see [`celesta.adapters`](adapters.md).

## Reference

::: celesta.rubrics
    options:
      members_order: source
      show_root_heading: false
