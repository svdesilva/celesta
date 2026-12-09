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
