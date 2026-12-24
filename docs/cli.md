# Command line

Installing celesta puts a `celesta` command on your path:

```bash
celesta trace path/to/traces.jsonl               # trace diagnostics table
celesta policy policy.yaml path/to/traces.jsonl  # audit traces against a PolicySet
celesta calibrate pairs.json --threshold 0.75    # judge-vs-human calibration
celesta gate celesta.yml baseline.jsonl candidate.jsonl  # SHIP / HOLD / ROLLBACK
celesta studio                                   # local web app (studio extra)
```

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

With neither `--markdown` nor `--json`, the memo goes to stdout. A one-line verdict summary
always goes to stderr, so `--json -` gives clean JSON to pipe into other tools.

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

Starts celesta Studio, a small web app that runs on your machine. It needs the optional
`studio` extra (FastAPI, Uvicorn and Jinja2):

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

**Traces** (`/traces`) takes a celesta span JSONL, an OpenTelemetry GenAI export or a
Langfuse export, lists every trace with its critical path, tokens, cost, errors and loops, and
opens each one as a timeline with the critical path and loop spans highlighted. "Use sample
traces" loads three synthetic runs to try it.

**Label** (`/label`) shows judged samples one at a time, without the judge's score, for
you to mark pass or fail (keys `P` and `F`). "Download calibration pairs" saves your labels
as a `CalibrationPair` list for `celesta calibrate` or `celesta gate --calibration`.

**Calibration** (`/calibration`) runs `JudgeCalibrator` on those labels, or on an uploaded
pairs file, and shows whether the judge is trustworthy: kappa, ECE, false-pass and
false-fail rates, a reliability diagram, an agreement table and per-slice numbers.

**Memo** (`/memo`) runs the gate on uploaded baseline and candidate result files (same format
as `celesta gate`, with an optional `celesta.yml`), can add the judge check from the current
calibration set, and downloads the decision memo as Markdown or the full decision as JSON.

Studio reads only the files you upload and keeps them in memory; stopping the process
discards them. Without the extra installed, the command prints the install line and exits
with code `2`.

### Public demo

`celesta studio --demo` is the mode for a public, hosted demo. Each visitor gets a session
cookie and their own in-memory session, preloaded with the bundled synthetic traces and
labeling set; the least recently used sessions are dropped past 200. Every route that reads an
uploaded file returns `403`, so the demo only ever shows sample data. "Start over" restores
the samples.

`deploy/studio-demo/Dockerfile` builds the demo image from the repository root, and
`render.yaml` is a [Render](https://render.com/) Blueprint for it (free plan, health check on
`/healthz`). Nothing is deployed until a maintainer connects the repository in Render.

```bash
docker build -f deploy/studio-demo/Dockerfile -t celesta-studio-demo .
docker run --rm -p 8765:8765 celesta-studio-demo   # http://localhost:8765/
```
