# Command line

Installing celesta puts a `celesta` command on your path:

```bash
celesta trace path/to/traces.jsonl               # trace diagnostics table
celesta trace v1.jsonl --diff v2.jsonl           # what changed between two trace sets
celesta policy policy.yaml path/to/traces.jsonl  # audit traces against a PolicySet
celesta calibrate pairs.json --threshold 0.75    # judge-vs-human calibration
celesta gate celesta.yml baseline.jsonl candidate.jsonl  # SHIP / HOLD / ROLLBACK
celesta studio                                   # local web app (studio extra)
```

## `celesta trace --diff`

Compares two span JSONL files, treating the first as the baseline and the second as the
candidate, with [`diff_traces`](api/traces.md#comparing-two-trace-sets). The metrics are
per-trace averages (and a p95 for the critical path) so sets of different sizes compare
like for like, and tool calls are listed per tool name.

```bash
celesta trace traces/v1.jsonl --diff traces/v2.jsonl                   # tables on stdout
celesta trace traces/v1.jsonl --diff traces/v2.jsonl --markdown diff.md --json diff.json
```

| Option | Effect |
|---|---|
| `--diff CANDIDATE` | Second span JSONL file; `JSONL_PATH` is the baseline. |
| `--markdown PATH` | Write the diff as Markdown to `PATH` (`-` for stdout). |
| `--json PATH` | Write the `TraceDiff` as JSON to `PATH` (`-` for stdout). |

With neither `--markdown` nor `--json`, the diff is printed as tables. The set names in the
output are the file names without their extension. Exit code `2` means a file could not be
read or parsed; the diff itself does not fail the command, since it describes a change
rather than judging it.

## `celesta calibrate`

Runs [`JudgeCalibrator`](api/calibration.md) on a JSON list of `CalibrationPair` objects
and prints the trustworthy/untrustworthy verdict with kappa, Spearman rho, ECE and the
false-pass rate. Exit code `0` when the judge is trustworthy, `1` when not, `2` for an
unreadable input file.

```bash
celesta calibrate pairs.json --threshold 0.75
celesta calibrate pairs.json --raters ratings.jsonl   # plus the human raters' agreement
celesta calibrate pairs.json --bootstrap 1000         # plus 95% bootstrap intervals
```

| Option | Effect |
|---|---|
| `--threshold T` | Pass threshold used to binarise both scores (default `0.75`). |
| `--raters RATINGS` | JSON array or JSONL of `{"sample_id", "rater", "score"}` records (also read as `rater_id` / `human_score`) from several human raters. Prints their agreement (Krippendorff's alpha on pass/fail and on the scores, Fleiss' kappa when every sample has the same number of ratings, raw agreement) and warns when it is too weak for the labels to serve as a standard. |
| `--bootstrap N` | Resample the pairs `N` times and print 95% bootstrap intervals for kappa, ECE and the error rates; warns when a trust metric's interval contains its threshold. |

## `celesta gate`

Runs [`PromotionGate`](api/gates.md) on per-sample results for what is live (the baseline)
and for the change you want to ship (the candidate), and writes the decision memo.

```bash
celesta gate examples/gate/celesta.yml \
  examples/gate/baseline.jsonl examples/gate/candidate.jsonl \
  --markdown memo.md --json decision.json
```

| Option | Effect |
|---|---|
| `--markdown PATH` | Write the Markdown memo to `PATH` (`-` for stdout). |
| `--json PATH` | Write the full `GateDecision` as JSON to `PATH` (`-` for stdout). |
| `--calibration PAIRS` | JSON list of `CalibrationPair` objects; adds the `judge_calibration` check. |
| `--release NAME` | Release name for the memo, overriding `release` in the config. |
| `--explain` | Validate the config and print its effective keys and checks instead of running the gate. |

With neither `--markdown` nor `--json`, the memo goes to stdout. A one-line verdict summary
always goes to stderr, so `--json -` gives clean JSON to pipe into other tools.

When the `sample_size` check runs (the default), the memo ends with a Power Curve table:
for a ladder of eval-set sizes, the smallest regression the gate would detect and the
probability that an equally good candidate passes the non-regression check, with the
current and required sizes marked. It is also in the JSON as `power_curve`.
### Decision JSON

`--json` writes the `GateDecision` model: the verdict, every check with its `passed`,
`severity` and `detail`, the bootstrap interval, pass and veto rates, segments and the
rollback triggers. Its JSON Schema is published at
[`schemas/celesta-gate-decision.schema.json`](schemas/celesta-gate-decision.schema.json)
(draft 2020-12) for dashboards, release bots and anything else that reads the file; the
GitHub Action's `json-path` output points at the same document. The schema is generated
from the model and a test fails if it drifts; after changing `GateDecision` or a model it
holds, regenerate it with:

```bash
python -c "import json; from celesta import GateDecision; print(json.dumps(GateDecision.model_json_schema(), indent=2))" \
  > docs/schemas/celesta-gate-decision.schema.json
```

Before 1.0 a release may add optional fields to the decision (see the
[public API page](public-api.md)); readers should ignore keys they do not know.

**Exit codes:** `0` for `SHIP`, `1` for `HOLD` or `ROLLBACK`, `2` for invalid input (a
missing file, an unknown config key, a malformed record). A CI step can fail on anything
but `SHIP` without parsing the output.

### Config file

YAML (or JSON), validated by `GateConfig`. Every key is optional; unknown keys are rejected
so a typo cannot silently loosen the gate. The [gate config page](gate-config.md) lists every
key, its range and default, and the JSON Schema for editor completion.

```yaml
release: summarizer-v2
pass_threshold: 0.6   # a sample passes when score >= this and it has no veto
seed: 42              # bootstrap seed, so the decision is reproducible
thresholds:           # any GateThresholds field
  min_pass_rate: 0.85
  max_regression: 0.02
  max_p95_latency_ms: 2500
  max_mean_cost_usd: 0.01
```

`thresholds` takes the fields of `GateThresholds`; anything left out keeps its default.

### Checking a config

`celesta gate CONFIG --explain` validates the file without result files and prints every
key with its effective value, whether it came from the file or is a default, and what it
means, followed by each gate check with its severity and when it runs (always, only with
`--calibration`, only when rows carry `latency_ms`, or off because a threshold is `null`).
It exits `0` when the config is valid and `2` when it is not.

```bash
celesta gate celesta.yml --explain
```

An invalid config, with or without `--explain`, is reported one problem per line, naming
the key by its path, what was expected and what was given. Unknown keys get the closest
valid name, or a pointer to the right level when a threshold was written at the top:

```text
celesta gate: celesta.yml is not a valid gate config:
  releese: unknown key (did you mean 'release'?)
  thresholds.min_pass_rat: unknown key (did you mean 'min_pass_rate'?)
  thresholds.max_regression: must be >= 0 (got -0.02)
  min_power: unknown key (it belongs under 'thresholds')
```

### Result files

A JSONL file (one object per line) or a JSON array, one record per test case:

```json
{"sample_id": "t001", "score": 0.86, "passed": true, "veto": false, "latency_ms": 1840, "cost_usd": 0.0041}
```

| Field | Required | Notes |
|---|---|---|
| `sample_id` | yes | Unique within the file. |
| `score` | yes | Between 0 and 1. `overall_score` is accepted too, so serialized `EvalResult`s work as is. |
| `passed` | no | Defaults to `score >= pass_threshold` and no veto. |
| `veto` | no | Also read as `veto_triggered`. Defaults to `false`. |
| `latency_ms`, `cost_usd` | no | Read from the candidate file for the latency and cost budgets. |
| `segment` | no | Segment name (language, tier, task type) for the `segment_non_regression` check. Taken from the baseline row, else the candidate row. |

Other fields are ignored. When both files hold the same `sample_id`s, candidate rows are
matched to baseline rows by id and the bootstrap is paired. Files of different lengths run
an unpaired bootstrap. Files of the same length with different ids are an error, since
pairing them by position would compare unrelated cases.

## `celesta studio`

Starts [celesta Studio](studio.md), a local web app for traces, labeling, judge calibration
and decision memos. It needs the optional `studio` extra:

```bash
pip install "celesta[studio]"
celesta studio            # http://127.0.0.1:8765/, opens a browser window
```

| Option | Effect |
|---|---|
| `--host HOST` | Interface to bind. The default, `127.0.0.1`, is reachable only from this machine. |
| `--port PORT` | Port to listen on (default `8765`). |
| `--no-browser` | Do not open a browser window. |
| `--demo` | Public-demo mode: each visitor gets their own session, preloaded with synthetic sample data, and uploads are off. |

Without the extra installed, the command prints the install line and exits with code `2`.
The [Studio guide](studio.md) walks through every page.
