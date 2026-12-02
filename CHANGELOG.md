# Changelog

All notable changes to `celesta` will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- Release workflow (`.github/workflows/release.yml`) that builds the sdist and wheel on
  `v*` tags, checks the tag matches the package version, smoke-tests the wheel and
  publishes to PyPI via trusted publishing (no stored API token).
- `tests/test_release_workflow.py` guarding the workflow's trigger, permissions and
  publish step, and that `celesta.__version__` matches `pyproject.toml`.
- "Releasing" section in `CONTRIBUTING.md`.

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
