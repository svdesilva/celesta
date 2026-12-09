# Changelog

All notable changes to `celesta` will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed
- README Docs badge now links to the Docs workflow runs, matching the CI badge.

### Added
- `tests/test_readme_badges.py` checks the README CI, Docs, Python and licence badges
  against `.github/workflows/` and `pyproject.toml`, so they can't silently drift.
### Fixed
- End-to-end example (`examples/end_to_end_ship_gate.py`) now uses a deterministic but noisy
  mock judge, so per-sample scores vary and the paired bootstrap CI in the Decision Memo has
  real width instead of collapsing to a single point.

### Added
- Tests asserting the bootstrap CI has non-zero width on noisy data (paired and unpaired) and
  in the end-to-end example.
### Added
- Release workflow (`.github/workflows/release.yml`) that builds the sdist and wheel on
  `v*` tags, checks the tag matches the package version, smoke-tests the wheel and
  publishes to PyPI via trusted publishing (no stored API token).
- `tests/test_release_workflow.py` guarding the workflow's trigger, permissions and
  publish step, and that `celesta.__version__` matches `pyproject.toml`.
- "Releasing" section in `CONTRIBUTING.md`.
### Added
- Full API reference pages for every module in `docs/api/`: an overview, a runnable usage
  snippet, quick-reference tables (criterion kinds, violation codes, gate checks, judge
  backends) and the mkdocstrings reference in source order.
- `tests/test_docs_snippets.py` executes every Python snippet in `docs/api/` so the docs
  fail CI when they drift from the code.
### Added
- Offline tests for the OpenAI, Anthropic and Gemini judge backends using fake SDK modules
  (no network, no provider SDKs required), covering request shape, API-key env fallback,
  empty-response handling and the missing-extra `ImportError`. `celesta.adapters` coverage
  rises from 73% to 100%.
### Added
- GitHub issue forms for bug reports and feature requests, an issue-template config
  linking to the docs, and a pull request template (What / Why / How tested / Closes #),
  with tests that validate the form schema.
### Added
- ADR 0001 "Separate scoring from deciding" in `docs/adr/`, with an ADR index, linked from the docs navigation under *Design Decisions*.
### Added
- `celesta.otel.load_otel_genai`: load OpenTelemetry GenAI semantic-convention spans (OTLP/JSON
  exports, Collector file-exporter JSON Lines, or Python SDK span JSON) into `TraceGraph`, one
  graph per trace. Maps `gen_ai.operation.name` to span kind, `gen_ai.usage.*` to token counts,
  and error status / `error.type` to span status; cost is read only from an opt-in attribute.
### Added
- `celesta.langfuse.load_langfuse`: load Langfuse trace exports (trace JSON with nested
  observations, `/api/public/traces` or `/api/public/observations` pages, flat observations, or
  JSON Lines) into `TraceGraph`, one graph per trace. Maps observation `type` to span kind,
  `usageDetails`/`usage` to tokens, `costDetails`/`calculatedTotalCost` to cost, and
  `level="ERROR"` to span status.
### Added
- `benchmarks/data/noisy_judge_v1.jsonl`: a small, CC0-licensed, fully synthetic judge-vs-human benchmark set (240 rows, 4 slices) with three simulated annotators, majority-vote human labels and a deliberately biased, overconfident judge, plus a datasheet, a machine-readable summary with a SHA-256 checksum (`noisy_judge_v1.summary.json`) and a deterministic generator (`benchmarks/build_noisy_dataset.py`) with a `--check` mode that fails when committed files drift.

## [0.1.0] - 2026-11-28

### Added
- Initial architecture and composable primitives:
  - `celesta.traces`: Execution DAG parsing, critical-path latency, cost attribution, and retry-loop detection.
  - `celesta.rubrics`: Versioned YAML/Python evaluation rubrics with deterministic, semantic, and veto criteria.
  - `celesta.policies`: Declarative tool governance, parameter constraints, and trace budget caps.
  - `celesta.calibration`: Judge-vs-human calibration diagnostics (Cohen's kappa, Spearman rho, ECE, slice confusion).
  - `celesta.gates`: Paired bootstrap CIs, Sequential Probability Ratio Tests (SPRT), Pareto frontier analysis, and auto-generated Decision Memos.
  - `celesta.adapters`: Model-agnostic OpenAI, Anthropic, Google Gemini, and deterministic replay adapters.
  - `celesta.cli`: Terminal diagnostics and gating commands.
