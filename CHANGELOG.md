# Changelog

All notable changes to `celesta` will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- `celesta gate CONFIG BASELINE CANDIDATE`: runs the promotion gate on per-sample result files
  (JSONL or a JSON array) with a YAML gate config, and writes the decision memo as Markdown
  (`--markdown`) and/or JSON (`--json`, `-` for stdout). Candidate rows are paired with
  baseline rows by `sample_id`; `--calibration` adds the judge check. Exits 0 on `SHIP`, 1 on
  `HOLD`/`ROLLBACK`, 2 on invalid input. Documented in `docs/cli.md`, with a synthetic example
  in `examples/gate/`.
- `GateConfig`: pydantic schema for the `celesta.yml` gate config (`release`, `pass_threshold`,
  `seed`, `thresholds`), with `GateConfig.from_yaml()`. `celesta gate` now validates its config
  with it. The JSON Schema is published at `docs/schemas/celesta-gate.schema.json` for editor
  completion, a test keeps it in sync, and `docs/gate-config.md` documents every key.
- Composite GitHub Action (`action.yml`, used as `svdesilva/celesta@<ref>`): installs celesta,
  runs `celesta gate` on a config and two result files, appends the memo to the job summary and
  fails the step unless the verdict is `SHIP` (`fail-on-hold: false` makes it warn instead).
  Outputs `verdict`, `exit-code`, `memo-path` and `json-path`. Documented in
  `docs/github-action.md`.
- Dogfood gate: a `Dogfood gate` CI workflow runs celesta's own action (`uses: ./`) on the
  end-to-end example agent. `examples/dogfood/export_results.py` writes the example's eval run
  as `celesta gate` inputs (baseline, candidate with latency and cost, calibration pairs), and
  `examples/dogfood/celesta.yml` mirrors the example's thresholds. The real run must `SHIP`; a
  negative control with baseline and candidate swapped must not. The example now exposes
  `build_eval_run()` so the in-process and CLI paths share one eval run.
- Release decisions archive (`docs/decisions/`, in the docs under Releases):
  `examples/dogfood/archive_decision.py [VERSION]` runs the dogfood gate in-process and writes
  the memo (`vX.Y.Z.md`, with a provenance note) and the full decision (`vX.Y.Z.json`) for that
  celesta version, then regenerates the index table (verdict, pass rate, mean delta with CI,
  failed blockers). HOLDs are archived as HOLDs, and existing entries are never overwritten
  without `--force`. A test keeps the committed index and memos in sync with their JSON.
  CONTRIBUTING's release steps now include archiving the memo.
- Ship-gate playground (`playground/`): a static page that runs the promotion gate and judge calibration in the browser, with four synthetic scenarios, a bootstrap chart, a copyable decision memo and share links. A CI job checks its verdicts against the Python package. `netlify.toml` publishes it.
- `examples/calibration_noisy_judge.py`: judge calibration demo on the public `noisy_judge_v1`
  set. Reports raw agreement, Cohen's kappa, ECE and false-pass/false-fail rates with row-level
  bootstrap 95% CIs, annotator-vs-annotator kappa for context, per-slice metrics and the
  reliability diagram (Markdown table, plus an optional PNG via `--plot`). The judge comes out
  not trustworthy (false-pass 21.2%), and the docs say so.
- `python benchmarks/run_benchmarks.py --check`: reruns every benchmark without writing and
  exits 1, listing each changed, missing or new metric, if the results drift from the committed
  `results.json` (absolute tolerance `1e-5`, configurable with `--tolerance`). A new
  `benchmarks` CI job runs it, plus `build_noisy_dataset.py --check`, on every push and PR.

### Changed
- `GateThresholds` now rejects unknown fields and out-of-range values (for example
  `min_pass_rate` outside [0, 1] or a negative `max_regression`) instead of ignoring or
  accepting them.
- `benchmarks/run_benchmarks.py` imports matplotlib lazily with the headless `Agg` backend and
  takes an output directory for its plots.
- `docs/statistics.md`: concepts page on the paired bootstrap CI, Wald's SPRT and ECE, with the
  formulas as implemented, how the gate uses each one, and their assumptions and caveats. Its
  worked examples run in CI. The docs site now loads MathJax so formulas render.

## [0.2.0] - 2026-12-09

### Added
- `celesta.otel.load_otel_genai`: load OpenTelemetry GenAI semantic-convention spans (OTLP/JSON
  exports, Collector file-exporter JSON Lines, or Python SDK span JSON) into `TraceGraph`, one
  graph per trace. Maps `gen_ai.operation.name` to span kind, `gen_ai.usage.*` to token counts,
  and error status / `error.type` to span status; cost is read only from an opt-in attribute.
- `celesta.langfuse.load_langfuse`: load Langfuse trace exports (trace JSON with nested
  observations, `/api/public/traces` or `/api/public/observations` pages, flat observations, or
  JSON Lines) into `TraceGraph`, one graph per trace. Maps observation `type` to span kind,
  `usageDetails`/`usage` to tokens, `costDetails`/`calculatedTotalCost` to cost, and
  `level="ERROR"` to span status.
- `benchmarks/data/noisy_judge_v1.jsonl`: a small, CC0-licensed, fully synthetic judge-vs-human
  benchmark set (240 rows, 4 slices) with three simulated annotators, majority-vote human labels
  and a deliberately biased, overconfident judge, plus a datasheet, a checksummed summary and a
  deterministic generator with a `--check` mode.
- Full API reference pages for every module in `docs/api/`, with runnable usage snippets that
  CI executes so the docs cannot drift from the code.
- ADR 0001 "Separate scoring from deciding" in `docs/adr/`.
- Release workflow (`.github/workflows/release.yml`) that builds and smoke-tests the sdist and
  wheel on `v*` tags and publishes to PyPI via trusted publishing (no stored API token).
- GitHub issue forms (bug, feature) and a pull request template.
- README badges for CI, docs, Python version and licence, with a test that keeps them in sync.

### Changed
- The end-to-end example is now a neutral support-ticket summarizer.
- The example's judge calibration set includes a realistic judge/human disagreement, so kappa
  and ECE sit below perfect while the gate still passes.

### Fixed
- The end-to-end example uses a deterministic but noisy mock judge, so the paired bootstrap CI
  in the Decision Memo has real width instead of collapsing to a single point.

### Tests
- Offline tests for the OpenAI, Anthropic and Gemini judge backends using fake SDK modules
  (no network). `celesta.adapters` coverage rises from 73% to 100%.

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
