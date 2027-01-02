# Gate config (`celesta.yml`)

`celesta gate` reads its settings from a YAML (or JSON) file, validated by
`celesta.GateConfig`. Every key is optional, and unknown keys are rejected at every level,
so a misspelled threshold fails the run instead of quietly falling back to its default.

```yaml
# yaml-language-server: $schema=https://svdesilva.github.io/celesta/schemas/celesta-gate.schema.json
release: summarizer-v2
pass_threshold: 0.6
seed: 42
thresholds:
  min_pass_rate: 0.85
  max_regression: 0.02
  max_p95_latency_ms: 2500
  max_mean_cost_usd: 0.01
```

## Top-level keys

| Key | Type | Default | Meaning |
|---|---|---|---|
| `release` | non-empty string | `candidate` | Release name in the memo. `--release` overrides it. |
| `pass_threshold` | number in [0, 1] | `0.75` | A sample with no explicit `passed` passes when `score >= pass_threshold` and it has no veto. Also the judge's pass threshold for `--calibration`. |
| `seed` | integer | `42` | Bootstrap seed, so the same inputs always give the same decision. |
| `thresholds` | mapping | all defaults | The `GateThresholds` below. |

## `thresholds`

| Key | Type | Default | Gate check it drives |
|---|---|---|---|
| `min_pass_rate` | number in [0, 1] | `0.80` | `rubric_pass_rate`: candidate pass rate ≥ this. |
| `max_veto_rate` | number in [0, 1] | `0.0` | `hard_veto_rate`: candidate veto rate ≤ this. |
| `max_regression` | number ≥ 0 | `0.02` | `statistical_non_regression`: bootstrap CI lower bound ≥ `-max_regression`. |
| `min_lift` | number | `-0.02` | `statistical_non_regression`: observed mean delta ≥ this. |
| `equivalence_margin` | number > 0 or `null` | `null` | `equivalence`: the 90% bootstrap CI of the delta must lie within ±this (TOST), for changes that should be quality-neutral. `null` disables the check. |
| `max_p95_latency_ms` | number > 0 or `null` | `null` | `p95_latency_budget`, when candidate rows carry `latency_ms`. |
| `max_mean_cost_usd` | number ≥ 0 or `null` | `null` | `mean_cost_budget`, when candidate rows carry `cost_usd`. |
| `require_calibrated_judge` | boolean | `true` | Whether a failing `judge_calibration` check blocks or only warns. |
| `max_policy_denies` | integer ≥ 0 | `0` | `policy_guardrails` (Python API only for now). |
| `min_power` | number in (0, 1) or `null` | `0.8` | `sample_size`: power the eval set needs against a `max_regression`-sized drop. `null` disables the check. |
| `require_adequate_sample` | boolean | `false` | Whether a failing `sample_size` check blocks or only warns. |
| `max_segment_regression` | number > 0 | `0.05` | `segment_non_regression`: a segment fails when its adjusted CI is below 0 and its drop exceeds this. Runs when rows carry `segment`. |
| `min_segment_size` | integer ≥ 2 | `20` | Segments with fewer paired samples are listed, not judged. |
| `correct_pass_rate_for_judge` | boolean | `false` | `rubric_pass_rate` uses the judge-corrected pass rate when `--calibration` is given. |

`celesta gate celesta.yml --explain` prints this table for your file, with the effective
value of every key and which checks it turns on; an invalid file is reported one problem
per line with the closest valid key name (see the [command-line page](cli.md#checking-a-config)).
How each check decides, and how the verdict follows from the checks, is in the
[gate checks table](api/gates.md#gate-checks). The statistics behind
`max_regression` are on the [statistics page](statistics.md).

## Editor support

The schema is published as JSON Schema at
[`schemas/celesta-gate.schema.json`](schemas/celesta-gate.schema.json). Editors that use the
YAML language server (VS Code with the Red Hat YAML extension, Neovim, JetBrains IDEs) pick it up
from the `# yaml-language-server: $schema=...` comment above, which gives completion, hover
docs and inline errors for typos and out-of-range values.

The decision that `celesta gate --json` writes has its own schema,
[`schemas/celesta-gate-decision.schema.json`](schemas/celesta-gate-decision.schema.json),
described on the [command-line page](cli.md#decision-json).

The file is generated from the model and a test fails if it drifts. After changing
`GateConfig` or `GateThresholds`, regenerate it with:

```bash
python -c "import json; from celesta import GateConfig; print(json.dumps(GateConfig.model_json_schema(), indent=2))" \
  > docs/schemas/celesta-gate.schema.json
```

## From Python

```python
from celesta import GateConfig, PromotionGate

config = GateConfig.from_yaml("celesta.yml")
gate = PromotionGate(config.thresholds)
```
