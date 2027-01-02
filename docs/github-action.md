# GitHub Action

The repository root holds a composite action, `svdesilva/celesta`, that installs celesta,
runs [`celesta gate`](cli.md#celesta-gate) and appends the decision memo to the job summary.
The step fails unless the verdict is `SHIP`, so it can block a merge on its own. For a
step-by-step rollout in another repository, see [Adopting the Gate](gate-guide.md).

```yaml
jobs:
  gate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      # ... produce baseline.jsonl and candidate.jsonl with your eval run ...
      - name: celesta Gate
        id: gate
        uses: svdesilva/celesta@main  # pin a release tag or commit SHA once one ships the action
        with:
          config: celesta.yml
          baseline: evals/baseline.jsonl
          candidate: evals/candidate.jsonl
      - run: echo "verdict=${{ steps.gate.outputs.verdict }}"
        if: always()
```

The config and result files use the same formats as the CLI: see the
[gate config page](gate-config.md) and [result files](cli.md#result-files).

## Inputs

| Input | Required | Default | Effect |
|---|---|---|---|
| `config` | yes | | Gate config (`celesta.yml`, YAML or JSON). |
| `baseline` | yes | | Baseline per-sample results (JSONL or a JSON array). |
| `candidate` | yes | | Candidate per-sample results (JSONL or a JSON array). |
| `calibration` | no | `""` | JSON list of `CalibrationPair` objects; adds the `judge_calibration` check. |
| `release` | no | `""` | Release name for the memo, overriding `release` in the config. |
| `fail-on-hold` | no | `"true"` | Fail the step on `HOLD` or `ROLLBACK`. With `"false"` it only warns. |
| `summary` | no | `"true"` | Append the Markdown memo to the job summary. |
| `comment` | no | `"false"` | Post the memo as one PR comment, updated in place on reruns. See [PR comment](#pr-comment). |
| `github-token` | no | `github.token` | Token used to post the PR comment. |
| `pr-number` | no | `""` | PR to comment on. Empty reads it from the `pull_request` event. |
| `python-version` | no | `"3.12"` | Python used to run celesta (via `actions/setup-python`). |
| `celesta-version` | no | `""` | pip requirement such as `celesta==0.3.0`. Empty installs from the action's own checkout, so the CLI matches the ref you pinned. |

## Outputs

| Output | Value |
|---|---|
| `verdict` | `SHIP`, `HOLD` or `ROLLBACK`. Unset when the input was invalid. |
| `exit-code` | Exit code of `celesta gate`: `0` SHIP, `1` HOLD or ROLLBACK, `2` invalid input. |
| `memo-path` | Path to the Markdown memo under `$RUNNER_TEMP`, for example to upload as an artifact. |
| `json-path` | Path to the full `GateDecision` as JSON ([schema](schemas/celesta-gate-decision.schema.json)). |

## PR comment

With `comment: "true"` the action also posts the memo on the pull request. The comment starts
with a hidden `<!-- celesta-gate -->` marker, so a rerun or a new push edits that one comment
instead of adding another. The job needs permission to write PR comments:

```yaml
on: pull_request

permissions:
  contents: read
  pull-requests: write

jobs:
  gate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      # ... produce baseline.jsonl and candidate.jsonl ...
      - uses: svdesilva/celesta@main
        with:
          config: celesta.yml
          baseline: evals/baseline.jsonl
          candidate: evals/candidate.jsonl
          comment: "true"
```

- The comment is posted on `HOLD` and `ROLLBACK` too, before the job fails, so reviewers see
  why. It is skipped on invalid input, where there is no memo.
- Outside a `pull_request` event (a push, a schedule) the step logs a notice and does nothing,
  unless you pass `pr-number`, for example from a `workflow_run` trigger.
- If the comment cannot be posted (most often a pull request from a fork, whose
  `github.token` is read-only), the step logs a warning and does **not** fail: the gate step
  alone decides pass or fail, and the memo is still in the job summary.
- Memos longer than GitHub's 65,536-character limit are truncated with a pointer to the job
  summary.

The same logic runs outside the action as `python -m celesta.github_comment --memo memo.md`,
reading `GITHUB_REPOSITORY`, `GITHUB_EVENT_PATH` and `CELESTA_GITHUB_TOKEN` (or
`GITHUB_TOKEN`), with `--repo` and `--pr` to override.

## Behaviour

- **Invalid input** (a missing file, an unknown config key, a malformed record) always fails
  the step with exit code `2`, whatever `fail-on-hold` says, and writes no summary: there is
  no decision to report.
- **HOLD or ROLLBACK** still writes the memo to the summary and sets every output before the
  step fails, so later steps with `if: always()` can read `verdict` and `memo-path`.
- Inputs reach the shell only through environment variables, never by expression
  interpolation inside the script, so a crafted file name cannot inject commands.

## Dogfooding

celesta gates itself with this action. The `Dogfood gate` workflow
(`.github/workflows/dogfood-gate.yml`) runs on every push and pull request to `main`:

1. `examples/dogfood/export_results.py` runs the eval from the
   [end-to-end example](examples.md) and writes `baseline.jsonl`, `candidate.jsonl` (with
   latency and cost per sample) and `calibration.json`.
2. The action, used as `uses: ./`, gates them with `examples/dogfood/celesta.yml`, whose
   thresholds mirror the example's `PromotionGate`. The verdict must be `SHIP`.
3. A negative control runs the action again with baseline and candidate swapped and
   `fail-on-hold: "false"`; the job fails if that run ships, so a gate that passes everything
   cannot go unnoticed.

The memo matches the example's in-process memo check for check, except
`policy_guardrails`: result files carry no traces, so the CLI has no policy reports to audit.

```bash
python examples/dogfood/export_results.py out/
celesta gate examples/dogfood/celesta.yml out/baseline.jsonl out/candidate.jsonl \
  --calibration out/calibration.json
```

Each release PR also archives this memo, for the release's version, in
[Release decisions](decisions/index.md):

```bash
python examples/dogfood/archive_decision.py           # writes docs/decisions/vX.Y.Z.{md,json}
```
