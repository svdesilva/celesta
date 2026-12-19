# Adopting celesta Gate in your repository

This guide takes a repository that already runs an eval suite to one where every pull request
gets a SHIP / HOLD / ROLLBACK decision memo, and a regression blocks the merge. It uses the
[GitHub Action](github-action.md); the [gate config](gate-config.md) and
[CLI](cli.md#celesta-gate) pages are the reference for each piece.

The path, in order:

1. Write your eval results as per-sample files.
2. Add a `celesta.yml` gate config.
3. Run the gate locally once.
4. Add the workflow, first in shadow mode.
5. Turn on blocking and make the check required.

## 1. Write per-sample result files

The gate compares two runs of the same test cases: a **baseline** (what ships today) and a
**candidate** (the change under review). Each run is one file with one record per test case,
as JSONL or a JSON array. Only `sample_id` and `score` (between 0 and 1) are required; the
full field list is under [result files](cli.md#result-files).

Most eval harnesses already produce a list of per-case results, so this is usually a few lines
at the end of the eval script:

```python
import json
from pathlib import Path

# Whatever your harness returns: one entry per test case.
results = [
    {"id": "ticket-001", "quality": 0.82, "latency_ms": 1310, "cost_usd": 0.0042},
    {"id": "ticket-002", "quality": 0.64, "latency_ms": 1525, "cost_usd": 0.0051},
]

out = Path("evals/candidate.jsonl")
out.parent.mkdir(parents=True, exist_ok=True)
with out.open("w", encoding="utf-8") as fh:
    for row in results:
        record = {
            "sample_id": row["id"],
            "score": row["quality"],
            "latency_ms": row["latency_ms"],
            "cost_usd": row["cost_usd"],
        }
        fh.write(json.dumps(record) + "\n")
```

Two things matter for a meaningful decision:

- **Stable ids.** Use the same `sample_id` for the same test case in both files. The gate then
  pairs rows by id and runs a paired bootstrap, which is much tighter than comparing two
  unrelated samples. Same-length files with different ids are rejected rather than paired by
  position.
- **Enough cases.** The bootstrap interval narrows roughly with the square root of the number
  of cases. With a few dozen cases, only large regressions are distinguishable from noise;
  see the [statistics page](statistics.md#1-paired-bootstrap-confidence-interval).

### Where the baseline comes from

Pick one of two setups:

- **Committed baseline.** Keep `evals/baseline.jsonl` in the repository and refresh it when a
  change merges. The PR job then only runs the candidate eval. This is cheaper, but a
  nondeterministic model makes the stored baseline drift from what a fresh run would give.
- **Fresh baseline.** Run the eval suite on both the PR's base commit and its head in the same
  job. It costs two eval runs per PR, but both sides see the same model versions, data and
  randomness, so the comparison is fairer. The workflow below shows this setup.

## 2. Add a gate config

Put a `celesta.yml` at the repository root. Every key is optional, so start small and tighten
later:

```yaml
# yaml-language-server: $schema=https://svdesilva.github.io/celesta/schemas/celesta-gate.schema.json
release: my-agent
pass_threshold: 0.7
thresholds:
  min_pass_rate: 0.80
  max_regression: 0.02
  max_p95_latency_ms: 3000
```

- `pass_threshold` is the score at which one case counts as a pass; `min_pass_rate` is the
  share of candidate cases that must pass.
- `max_regression` is how far below zero the lower bound of the 95% CI on the mean score
  delta may fall. `0.02` tolerates a drop of at most two points that the data cannot rule out.
- Latency and cost budgets only apply when candidate rows carry `latency_ms` / `cost_usd`.

Unknown keys and out-of-range values fail the run, so a typo cannot silently fall back to a
default. The `$schema` comment gives completion and inline errors in most editors. All keys
are on the [gate config page](gate-config.md).

## 3. Run the gate locally

Before wiring CI, run the gate once on real files to see the memo and tune the thresholds.
Until celesta v0.3.0 is on PyPI, install it from GitHub:

```bash
pip install "celesta @ git+https://github.com/svdesilva/celesta@main"
celesta gate celesta.yml evals/baseline.jsonl evals/candidate.jsonl --markdown -
echo "exit code: $?"   # 0 SHIP, 1 HOLD or ROLLBACK, 2 invalid input
```

If the verdict surprises you, the **Gate Checks** table in the memo names the check that
failed and the numbers behind it. Adjust `celesta.yml` until the gate agrees with your own
judgement on a few known-good and known-bad changes, then commit it.

## 4. Add the workflow in shadow mode

Start with `fail-on-hold: "false"`: the job posts the memo and warns on HOLD but never blocks.
Run it like this for a while to see how often it would have blocked, and on what.

```yaml
# .github/workflows/celesta-gate.yml
name: celesta Gate

on: pull_request

permissions:
  contents: read
  pull-requests: write

jobs:
  gate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0

      - name: Eval the base commit
        run: |
          git checkout --quiet "${{ github.event.pull_request.base.sha }}"
          python evals/run.py --out "$RUNNER_TEMP/baseline.jsonl"

      - name: Eval the PR head
        run: |
          git checkout --quiet "${{ github.event.pull_request.head.sha }}"
          python evals/run.py --out "$RUNNER_TEMP/candidate.jsonl"

      - name: celesta Gate
        id: gate
        uses: svdesilva/celesta@main  # pin a commit SHA; see "Pin the action" below
        with:
          config: celesta.yml
          baseline: ${{ runner.temp }}/baseline.jsonl
          candidate: ${{ runner.temp }}/candidate.jsonl
          release: pr-${{ github.event.pull_request.number }}
          fail-on-hold: "false"
          comment: "true"
```

Replace `python evals/run.py ...` with your own eval command (and its setup steps: dependencies,
API keys from secrets). With a committed baseline, drop the first eval step and point
`baseline` at `evals/baseline.jsonl`.

Each run writes the memo to the job summary and, with `comment: "true"`, keeps one PR comment
up to date. On pull requests from forks `github.token` cannot write comments, so the step
warns and carries on; the memo is still in the job summary. Every input and output is listed
on the [GitHub Action page](github-action.md#inputs).

### Pin the action

`@main` follows the latest commit, so the gate's behaviour can change under you. Pin a full
commit SHA (and let Dependabot or Renovate bump it):

```yaml
uses: svdesilva/celesta@<commit-sha>  # main as of <date>
```

With `celesta-version` left empty, the action installs celesta from that same commit, so the
action and the CLI always match.

## 5. Turn on blocking

Once the shadow runs agree with your reviewers:

1. Remove `fail-on-hold: "false"` (the default is `"true"`). HOLD and ROLLBACK now fail the
   step, after the memo and comment are written.
2. In the repository's branch protection (or ruleset) for your default branch, add the
   `gate` job as a **required status check**. GitHub shows it under the job name, here
   `gate`.

A failing gate now blocks the merge. If your branch protection lets admins bypass required
checks, an override still leaves the memo on the PR as the record of what was overridden.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Step fails with exit code `2`, no memo | Invalid input: a missing file, an unknown config key or a malformed record. The log line above the error names it. |
| "same length but different sample_ids" | Baseline and candidate cover the same number of cases with different ids. Make ids stable across runs. |
| Very wide CI, HOLD on a harmless change | Too few cases, or ids that do not match so the bootstrap is unpaired. Add cases or fix the ids. |
| No PR comment, a warning in the log | The token cannot write: a fork PR, or `pull-requests: write` missing from `permissions`. |
| No PR comment, a notice in the log | The run was not a `pull_request` event. Pass `pr-number` for `workflow_run` or other triggers. |
| `verdict` output is empty | The gate step hit invalid input, so no decision was made. |
