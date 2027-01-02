# celesta backlog

Ordered work queue for the v0.1.1 → v0.5.0 roadmap. The daily build routine takes the
**first unchecked item** whose branch does not already exist on `origin`, ships it as one
focused PR, and ticks the box in that same PR. Humans review and merge; nothing lands on
`main` without a merge.

Rules for every item: one concern per PR, under ~400 changed lines, tests for new
behaviour, `ruff check`, `ruff format --check`, `mypy src`, `pytest` and
`mkdocs build --strict` all green, CHANGELOG `Unreleased` entry updated.

Items marked **(deferred)** are skipped by the routine until the marker is removed.
Item numbers are stable IDs, not order: work follows the order of the list.

## v0.1.1: Launch hygiene

- [x] 01 `docs/readme-badges`: add CI, docs, Python-version and license badges to README
- [x] 02 `fix/bootstrap-ci-variance`: end-to-end example uses noisy per-sample scores so the bootstrap CI has real width; add a test that the CI width is > 0 on noisy data
- [x] 03 `ci/pypi-trusted-publishing`: release workflow that builds sdist+wheel and publishes to PyPI via trusted publishing on `v*` tags
- [x] 03a `fix/calibration-demo-realism`: end-to-end example's calibration pairs include realistic judge/human disagreement so kappa and ECE are below perfect; add a test that the example's kappa is < 1.0
- [x] 04 `docs/api-reference`: replace the one-line API stubs with full mkdocstrings pages per module, with a usage snippet each
- [x] 05 `test/adapters-coverage`: raise `adapters.py` coverage from 73% to ≥ 90% with mocked backends (no network)
- [x] 06 `chore/issue-pr-templates`: issue templates (bug, feature), PR template (what / why / how tested / Closes #)
- [x] 07 `docs/adr-0001`: ADR 0001 "Separate scoring from deciding" in `docs/adr/`, linked from mkdocs nav
- [x] 07a `chore/neutral-example-names`: rename the end-to-end example's agent, spans and outputs to a neutral, generic domain (e.g. a support-ticket summarizer); update docs and tests that reference them
- [x] 08 `release/v0.1.1`: shipped together with 09–11 as v0.2.0 (see `docs/releases/v0.2.0.md`)

## v0.2.0: Real data (released; 12–14 shipped in v0.2.1)

- [x] 09 `feat/otel-genai-import`: load OpenTelemetry GenAI semantic-convention spans (JSON export) into `TraceGraph`
- [x] 10 `feat/langfuse-import`: load a Langfuse trace export into `TraceGraph`
- [x] 11 `bench/public-dataset`: small, licensed public benchmark set (synthetic but noisy) with human labels in `benchmarks/data/`, with a datasheet
- [x] 12 `feat/calibration-real-demo`: calibration example on the noisy set; report kappa, ECE and the reliability diagram honestly
- [x] 13 `ci/benchmarks-regenerate`: CI job that reruns `run_benchmarks.py` and fails if `results.json` drifts unexpectedly
- [x] 14 `docs/concepts-statistics`: concepts page explaining bootstrap, SPRT and ECE with formulas
- [x] 15 `release/v0.2.0`: shipped
- [x] 15a `release/v0.2.1`: bump version, CHANGELOG, release notes once 12–14 are merged

## v0.3.0: celesta Gate (released)

- [x] 16 `feat/gate-cli-json`: `celesta gate` CLI that reads a config + two result files and emits memo Markdown and JSON
- [x] 17 `feat/gate-config-schema`: pydantic schema + docs for `celesta.yml` gate config
- [x] 18 `feat/github-action`: composite GitHub Action `action.yml` that runs `celesta gate` and writes the memo to the job summary
- [x] 19 `feat/action-pr-comment`: action option to post/update a single PR comment with the memo
- [x] 20 `feat/pytest-plugin`: pytest plugin with `assert_ship(gate)` and a `--celesta-gate` flag
- [x] 21 `ci/dogfood-gate`: run celesta Gate on celesta's own example agent in CI
- [x] 22 `docs/decisions-archive`: write each release's memo into `docs/decisions/`
- [x] 23 `docs/gate-guide`: guide page for adopting the action in another repo
- [x] 39 `feat/gate-judge-corrected-pass-rate`: correct the candidate pass rate for the judge's measured false-pass/false-fail rates (Rogan-Gladen); show it in the memo and optionally gate on it
- [x] 40 `feat/gate-sample-size`: flag eval sets too small to detect a `max_regression`-sized drop, and report the sample size needed
- [x] 41 `feat/gate-segment-checks`: per-segment non-regression with a multiple-comparison correction, so one regressed segment holds the release
- [x] 24 `release/v0.3.0`

## v0.4.0: celesta Studio (released)

Taken off hold after v0.3.0 (2026-12-24).

- [x] 25 `feat/studio-skeleton`: `celesta studio` command launching a minimal local web app (FastAPI + HTMX or Streamlit, optional `studio` extra)
- [x] 26 `feat/studio-trace-viewer`: upload JSONL, render critical path, loops and cost
- [x] 27 `feat/studio-labeling`: label samples pass/fail to build a calibration set
- [x] 28 `feat/studio-calibration-view`: reliability diagram + kappa from labels
- [x] 29 `feat/studio-memo-export`: export decision memo as Markdown
- [x] 30 `test/studio-e2e`: end-to-end tests for the app
- [x] 31 `deploy/studio-demo`: deploy config for a public demo with sample data only
- [x] 32 `docs/studio-guide`
- [x] 33 `release/v0.4.0`

## v0.5.0: Launch (released)

- [x] 34 `refactor/public-api-freeze`: define and test the typed public API in `celesta.__all__`
- [x] 35 `perf/trace-bench`: benchmark trace analysis on 10k-span traces; document numbers
- [x] 36 `docs/launch-post`: write-up in `docs/blog/` on why ship gates need statistics
- [x] 37 `docs/retro-memo`: retro memo across all release decisions
- [x] 38 `release/v0.5.0`

## v0.6.0: Post-launch

- [x] 42 `feat/gate-equivalence-test`: TOST equivalence check (`equivalence_margin`) for quality-neutral changes, in the gate config and memo
- [x] 43 `feat/calibration-bootstrap-ci`: bootstrap confidence intervals for kappa, ECE and the error rates in the calibration report, with an unsettled-verdict warning
- [x] 44 `feat/langfuse-import-scores`: map Langfuse scores (human annotation + judge eval per trace) onto `CalibrationPair` with `load_langfuse_scores`
- [x] 45 `feat/memo-json-schema`: publish the `GateDecision` JSON Schema for `celesta gate --json` consumers, kept in sync by a test
- [x] 46 `feat/trace-diff`: `diff_traces` and `celesta trace --diff` compare two trace sets on critical-path latency, cost, loops and tool-call distribution, as Markdown or JSON
- [x] 47 `feat/gate-config-explain`: `celesta gate CONFIG --explain` validates a config and prints effective keys, defaults and checks; invalid configs get one precise message per problem with close-match key suggestions
- [x] 48 `feat/calibration-inter-rater`: Krippendorff's alpha and Fleiss' kappa across several human raters, on the calibration report and `celesta calibrate --raters`, tested against published examples
- [x] 49 `feat/gate-power-curve`: detectable-regression and achieved-power curve by eval-set size (`PromotionGate.power_curve`), carried on the decision and printed in the memo
