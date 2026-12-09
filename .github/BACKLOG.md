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
- [ ] 02 `fix/bootstrap-ci-variance`: end-to-end example uses noisy per-sample scores so the bootstrap CI has real width; add a test that the CI width is > 0 on noisy data
- [ ] 01 `docs/readme-badges`: add CI, docs, Python-version and license badges to README
- [x] 02 `fix/bootstrap-ci-variance`: end-to-end example uses noisy per-sample scores so the bootstrap CI has real width; add a test that the CI width is > 0 on noisy data
- [ ] 03 `ci/pypi-trusted-publishing`: release workflow that builds sdist+wheel and publishes to PyPI via trusted publishing on `v*` tags
- [ ] 03a `fix/calibration-demo-realism`: end-to-end example's calibration pairs include realistic judge/human disagreement so kappa and ECE are below perfect; add a test that the example's kappa is < 1.0
- [x] 03 `ci/pypi-trusted-publishing`: release workflow that builds sdist+wheel and publishes to PyPI via trusted publishing on `v*` tags
- [ ] 04 `docs/api-reference`: replace the one-line API stubs with full mkdocstrings pages per module, with a usage snippet each
- [x] 04 `docs/api-reference`: replace the one-line API stubs with full mkdocstrings pages per module, with a usage snippet each
- [ ] 05 `test/adapters-coverage`: raise `adapters.py` coverage from 73% to ≥ 90% with mocked backends (no network)
- [x] 05 `test/adapters-coverage`: raise `adapters.py` coverage from 73% to ≥ 90% with mocked backends (no network)
- [ ] 06 `chore/issue-pr-templates`: issue templates (bug, feature), PR template (what / why / how tested / Closes #)
- [x] 06 `chore/issue-pr-templates`: issue templates (bug, feature), PR template (what / why / how tested / Closes #)
- [ ] 07 `docs/adr-0001`: ADR 0001 "Separate scoring from deciding" in `docs/adr/`, linked from mkdocs nav
- [ ] 07a `chore/neutral-example-names`: rename the end-to-end example's agent, spans and outputs to a neutral, generic domain (e.g. a support-ticket summarizer); update docs and tests that reference them
- [x] 07 `docs/adr-0001`: ADR 0001 "Separate scoring from deciding" in `docs/adr/`, linked from mkdocs nav
- [ ] 08 `release/v0.1.1`: bump version, CHANGELOG, tag-ready release notes

## v0.2.0: Real data

- [x] 09 `feat/otel-genai-import`: load OpenTelemetry GenAI semantic-convention spans (JSON export) into `TraceGraph`
- [ ] 10 `feat/langfuse-import`: load a Langfuse trace export into `TraceGraph`
- [ ] 09 `feat/otel-genai-import`: load OpenTelemetry GenAI semantic-convention spans (JSON export) into `TraceGraph`
- [x] 10 `feat/langfuse-import`: load a Langfuse trace export into `TraceGraph`
- [ ] 11 `bench/public-dataset`: small, licensed public benchmark set (synthetic but noisy) with human labels in `benchmarks/data/`, with a datasheet
- [x] 11 `bench/public-dataset`: small, licensed public benchmark set (synthetic but noisy) with human labels in `benchmarks/data/`, with a datasheet
- [ ] 12 `feat/calibration-real-demo`: calibration example on the noisy set; report kappa, ECE and the reliability diagram honestly
- [ ] 13 `ci/benchmarks-regenerate`: CI job that reruns `run_benchmarks.py` and fails if `results.json` drifts unexpectedly
- [ ] 14 `docs/concepts-statistics`: concepts page explaining bootstrap, SPRT and ECE with formulas
- [ ] 15 `release/v0.2.0`

## v0.3.0: celesta Gate

- [ ] 16 `feat/gate-cli-json`: `celesta gate` CLI that reads a config + two result files and emits memo Markdown and JSON
- [ ] 17 `feat/gate-config-schema`: pydantic schema + docs for `celesta.yml` gate config
- [ ] 18 `feat/github-action`: composite GitHub Action `action.yml` that runs `celesta gate` and writes the memo to the job summary
- [ ] 19 `feat/action-pr-comment`: action option to post/update a single PR comment with the memo
- [ ] 20 `feat/pytest-plugin`: pytest plugin with `assert_ship(gate)` and a `--celesta-gate` flag
- [ ] 21 `ci/dogfood-gate`: run celesta Gate on celesta's own example agent in CI
- [ ] 22 `docs/decisions-archive`: write each release's memo into `docs/decisions/`
- [ ] 23 `docs/gate-guide`: guide page for adopting the action in another repo
- [ ] 24 `release/v0.3.0`

## v0.4.0: celesta Studio (deferred)

On hold until the v0.3.0 GitHub Action has real users; decide go/no-go after v0.3.0.

- [ ] 25 `feat/studio-skeleton` **(deferred)**: `celesta studio` command launching a minimal local web app (FastAPI + HTMX or Streamlit, optional `studio` extra)
- [ ] 26 `feat/studio-trace-viewer` **(deferred)**: upload JSONL, render critical path, loops and cost
- [ ] 27 `feat/studio-labeling` **(deferred)**: label samples pass/fail to build a calibration set
- [ ] 28 `feat/studio-calibration-view` **(deferred)**: reliability diagram + kappa from labels
- [ ] 29 `feat/studio-memo-export` **(deferred)**: export decision memo as Markdown
- [ ] 30 `test/studio-e2e` **(deferred)**: end-to-end tests for the app
- [ ] 31 `deploy/studio-demo` **(deferred)**: deploy config for a public demo with sample data only
- [ ] 32 `docs/studio-guide` **(deferred)**
- [ ] 33 `release/v0.4.0` **(deferred)**

## v0.5.0: Launch

- [ ] 34 `refactor/public-api-freeze`: define and test the typed public API in `celesta.__all__`
- [ ] 35 `perf/trace-bench`: benchmark trace analysis on 10k-span traces; document numbers
- [ ] 36 `docs/launch-post`: write-up in `docs/blog/` on why ship gates need statistics
- [ ] 37 `docs/retro-memo`: retro memo across all release decisions
- [ ] 38 `release/v0.5.0`
