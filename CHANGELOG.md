# Changelog

All notable changes to `celesta` will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- `PromotionGate.power_curve(delta_std, margin, ...)`: for a ladder of eval-set sizes (25
  to 3200, plus the required and current sizes), the smallest regression the
  non-regression check detects at the target power and the probability that an equally
  good candidate passes the check against `max_regression`, as a `PowerCurve` of
  `PowerPoint`s (both exported from `celesta`) with a Markdown table. Every decision that
  runs the `sample_size` check carries its curve in `GateDecision.power_curve`, the memo
  prints it as a Power Curve section, and the check's detail now states the power at the
  current size.
- Inter-rater agreement for the human labels: `rater_agreement` (exported from `celesta`,
  returning a `RaterAgreement`) takes each rater's score per sample and computes
  Krippendorff's alpha on pass/fail and on the raw scores (any number of raters, missing
  ratings allowed), Fleiss' kappa on pass/fail when every sample has the same number of
  ratings, and the raw pairwise agreement; both statistics are tested against the
  published Krippendorff (2011) and Fleiss (1971) examples. `JudgeCalibrator.evaluate(pairs,
  rater_scores=...)` fills `CalibrationReport.rater_agreement` and warns when alpha is
  below `min_rater_alpha` (default 0.667), since the judge's kappa is then measured against
  noisy labels; `is_trustworthy` is unchanged. `celesta calibrate --raters RATINGS` reads
  `{sample_id, rater, score}` records (JSON array or JSONL) and prints the same figures.
- `celesta gate CONFIG --explain`: validates a gate config without result files and prints
  every key with its effective value, whether it came from the file or is a default, and
  its meaning, plus each gate check with its severity and when it runs. Exit 0 when valid,
  2 when not.

### Changed
- `celesta gate` reports an invalid config one problem per line, naming the key by its
  dotted path, what was expected and what was given; an unknown key gets the closest valid
  name or a pointer to the right level (`format_config_errors` in `celesta.gates`,
  provisional).
- `diff_traces` (exported from `celesta`, with `TraceDiff`, `TraceSetSummary`, `MetricDelta`
  and `ToolCallDelta`): compares a baseline and a candidate set of `TraceGraph`s on spans,
  critical-path latency (mean and p95), cost, tokens, loops, errors and tool calls per
  trace, plus a per-tool call-rate table, and renders the result as Markdown or JSON.
  `celesta trace BASELINE --diff CANDIDATE` prints the same tables, or writes them with
  `--markdown` / `--json`.
- JSON Schema for the decision that `celesta gate --json` and the GitHub Action's `json-path`
  write, generated from `GateDecision` and published at
  `docs/schemas/celesta-gate-decision.schema.json` (draft 2020-12, titled "celesta gate
  decision"). A test keeps it in sync with the model and validates the archived release
  decisions and a fresh CLI run against it. Documented on the command-line page.
- `load_langfuse_scores` (exported from `celesta`): pairs a human score with a judge score per
  trace from a Langfuse export (the `scores` array of a trace object, a `GET /api/public/scores`
  page, a score list or JSON Lines) and returns `CalibrationPair` rows for `JudgeCalibrator`.
  Optional `confidence` and `slice_by` scores map to `judge_confidence` and `slice_name`,
  `BOOLEAN` scores become 0/1, `value_ranges` rescales ratings not on `[0, 1]`, and the
  latest score of a name wins when a trace was scored twice.
- Bootstrap intervals on the calibration report: `JudgeCalibrator(n_bootstrap=N)` (plus
  `bootstrap_alpha` and `seed`) resamples the pairs and fills `CalibrationReport.intervals`
  with a `MetricInterval` (exported from `celesta`) for Cohen's kappa, ECE, and the false-pass
  and false-fail rates; `report.interval(name)` looks one up. When a trust metric's interval
  contains its threshold the report warns that the verdict is not settled.
  `celesta calibrate --bootstrap N` prints the intervals. `is_trustworthy` is unchanged.
- `equivalence` gate check: set `GateThresholds(equivalence_margin=...)` (also a `celesta.yml`
  key) for changes that should be quality-neutral, such as a cheaper model or a prompt
  refactor. `equivalence_test` runs two one-sided tests (TOST) on the same paired bootstrap
  resamples as the non-regression check, and the check passes when the 90% interval of the
  delta lies within `±equivalence_margin`, so a gain beyond the margin holds the release as
  much as a loss does. New `EquivalenceResult` (exported from `celesta`),
  `GateDecision.equivalence`, and a TOST interval row in the memo.

- Site: a bold electric-cyan hue of its own for the page, glass, accent and the field of light, so it stands apart from the other SdS sites. The shared `sds-field.js` now takes its colours from `--field-base` and `--field-rose`.

## [0.5.0] - 2026-12-25

### Fixed
- CHANGELOG: the 0.4.0 (celesta Studio) entries had been filed under 0.3.0, leaving the 0.4.0
  section empty. They now sit under 0.4.0, and 0.3.0 lists only what shipped in 0.3.0.

## [0.4.0] - 2026-12-24

### Added
- celesta Studio skeleton: `celesta studio [--host] [--port] [--no-browser]` starts a local
  FastAPI app (new optional `studio` extra: FastAPI, Uvicorn, Jinja2, python-multipart) with
  a home page, a session reset and `/healthz`. State is kept in memory only. Without the
  extra, the command prints the install line and exits 2. `celesta.studio.create_app()`
  builds the app for embedding and tests.
- Studio trace viewer (`/traces`): upload a celesta span JSONL, OpenTelemetry GenAI or Langfuse
  export (or load the bundled synthetic support-ticket traces) to list every trace with spans,
  critical path, tokens, cost, errors and loops; each trace opens a timeline with the critical
  path highlighted, loop spans marked, errors shown inline, and cost and time by span kind.
- Studio labeling (`/label`): load judged samples (JSON or JSONL with `sample_id`, the judge's
  score and optional `input`, `output`, `judge_confidence`, `slice`) or a bundled synthetic
  set, and label each one pass or fail (keys `P` / `F`) with the judge's score hidden until it
  is labeled. Labels can be changed or cleared, and export as a `CalibrationPair` list
  (`calibration_pairs.json`) that `celesta calibrate` and `celesta gate --calibration` read.
- Studio calibration view (`/calibration`): runs `JudgeCalibrator` on your labels (or an
  uploaded calibration pairs file) and shows the trustworthy/not verdict, kappa, raw agreement,
  ECE, false-pass and false-fail rates, Spearman rho, the calibrator's warnings, a reliability
  diagram (inline SVG, dot size by bin count), the judge-vs-human agreement table and per-slice
  metrics. The pass threshold and the kappa, ECE and false-pass limits are adjustable.
- Studio memo export (`/memo`): upload baseline and candidate result files and an optional
  `celesta.yml` (or use the bundled example), optionally add the judge check from the current
  calibration set, and get the verdict, every check with its severity, the memo preview and
  downloads as Markdown (`memo-<release>.md`) and JSON. Decisions are identical to
  `celesta gate` on the same inputs.
- Studio public-demo mode, `celesta studio --demo` / `create_app(demo=True)`: each visitor gets
  a session cookie (HttpOnly, SameSite=Lax, Secure behind HTTPS) and their own in-memory
  session preloaded with the synthetic samples, capped at 200 sessions (least recently used
  dropped); upload routes return 403 and their forms are hidden; a banner says the data is
  synthetic. Deploy config: `deploy/studio-demo/Dockerfile` (non-root, health check) and a
  Render Blueprint, `render.yaml`. The example-files memo can now add the judge check too.
- `docs/studio.md`: Studio guide (install, a typical session, each page with a screenshot,
  every input format with an example, the public demo, limits), in the docs navigation and
  linked from the README and the CLI page. A test parses its input examples with Studio's
  own loaders and checks its screenshots exist.

### Changed
- Studio memo page: the optional-field labels sit on one line, and the example-files judge
  check starts checked like the upload form's.
- `celesta.cli` exposes the gate's core as `run_gate(config, baseline, candidate,
  calibration_pairs=None, release=None)` and `parse_gate_results(text, source)`, which
  `celesta gate` and Studio share. The command's behaviour is unchanged.

### Fixed
- Studio pages link their stylesheet and script by root-relative path instead of an absolute
  `http://` URL, so they load behind an HTTPS proxy.

### Tests
- `tests/test_studio_e2e.py`: starts the real `celesta studio` command and drives the whole
  journey over HTTP (sample traces, labeling the full synthetic set, exported pairs, the
  calibration verdict, the gate shipping without the judge check and holding with it, memo
  downloads, reset), crawls every internal link, checks page structure, and, where Playwright
  and Chromium are installed, labels with the `P`/`F` shortcuts in a real browser.

## [0.3.0] - 2026-12-24

### Added
- `segment_non_regression` gate check: pass `segments` (sample_id to segment name) to
  `PromotionGate.evaluate`, or a `segment` field on `celesta gate` result rows, and each
  segment with at least `min_segment_size` paired samples gets its own paired bootstrap CI
  at a Bonferroni-adjusted alpha. A segment whose CI is entirely below 0 and whose drop
  exceeds `max_segment_regression` (default 0.05) holds the release, even when the overall
  delta passes. New `SegmentResult` model, `GateDecision.segments` and a Segments table in
  the memo.
- `sample_size` gate check: says whether the eval set is large enough for the
  non-regression check to pass an equally good candidate with probability `min_power`
  (default 0.8) against a `max_regression`-sized drop, how many samples it needs, and the
  smallest margin the current set supports. A warning by default; a blocker with
  `require_adequate_sample=True`. `PromotionGate.required_sample_size` plans an eval set
  ahead of time. The memo shows the sample count and the count needed.
- Judge-corrected pass rate: `CalibrationReport.correct_pass_rate` estimates the true pass
  rate from a judge-measured one using the judge's false-pass and false-fail rates
  (Rogan-Gladen). `PromotionGate` reports it in the memo and `GateDecision` whenever a
  calibration report is given, and gates on it with
  `GateThresholds(correct_pass_rate_for_judge=True)` (also a `celesta.yml` key).
- `benchmarks/trace_bench.py`: wall-clock benchmark of `TraceGraph` construction and each
  diagnostic on three deterministic 10,000-span trace shapes (long agent loop, wide fan-out,
  4-ary tree), plus a probe for the deepest chain `diagnose()` handles. A full `diagnose()`
  takes about 25–35 ms per 10k-span trace; numbers and the known depth limit (about 496 nested
  spans, from recursion) are in `docs/benchmarks.md`.
- `celesta gate CONFIG BASELINE CANDIDATE`: runs the promotion gate on per-sample result files
  (JSONL or a JSON array) with a YAML gate config, and writes the decision memo as Markdown
  (`--markdown`) and/or JSON (`--json`, `-` for stdout). Candidate rows are paired with
  baseline rows by `sample_id`; `--calibration` adds the judge check. Exits 0 on `SHIP`, 1 on
  `HOLD`/`ROLLBACK`, 2 on invalid input. Documented in `docs/cli.md`, with a synthetic example
  in `examples/gate/`.
- `docs/releases/retro.md`: retro memo across every release decision so far (0.1.0, 0.2.0,
  0.2.1, folding 0.1.1 into 0.2.0, publish switches, deferring Studio, the
  playground), drawn from the repository record. A test checks that its releases and dates
  match the changelog and its links resolve.
- Typed public API freeze: `celesta.__all__` is the stable surface, pinned by
  `tests/test_public_api.py` (names, `Literal` values, docstrings, fully annotated signatures,
  `py.typed`). Every submodule now declares `__all__`. New `docs/public-api.md` page lists what
  is stable, what is provisional and how the API changes.
- Re-exported from `celesta`: the `CriterionScorer` protocol and the `Verdict`, `SPRTStatus`,
  `DecisionAction`, `SpanKind` and `SpanStatus` `Literal` aliases.
- `GateConfig` (exported from `celesta`): pydantic schema for the `celesta.yml` gate config (`release`, `pass_threshold`,
  `seed`, `thresholds`), with `GateConfig.from_yaml()`. `celesta gate` now validates its config
  with it. The JSON Schema is published at `docs/schemas/celesta-gate.schema.json` for editor
  completion, a test keeps it in sync, and `docs/gate-config.md` documents every key.
- Composite GitHub Action (`action.yml`, used as `svdesilva/celesta@<ref>`): installs celesta,
  runs `celesta gate` on a config and two result files, appends the memo to the job summary and
  fails the step unless the verdict is `SHIP` (`fail-on-hold: false` makes it warn instead).
  Outputs `verdict`, `exit-code`, `memo-path` and `json-path`. Documented in
  `docs/github-action.md`.
- pytest plugin (`celesta.pytest_plugin`, registered automatically through the `pytest11`
  entry point): `assert_ship(decision)` fails a test with the failed checks and the decision
  memo unless the verdict is `SHIP`; the `celesta_gate` fixture runs the gate with the
  thresholds, release name and seed of a `celesta.yml` given by `--celesta-gate PATH` or the
  `celesta_gate` ini key (defaults otherwise). A missing or invalid config is a pytest usage
  error. Documented in `docs/api/pytest_plugin.md`.
- GitHub Action `comment: "true"` input: posts the decision memo as a single PR comment,
  found again by a hidden marker and updated in place on reruns. It also posts on `HOLD` and
  `ROLLBACK`, skips non-PR events (or targets `pr-number`), and warns instead of failing when
  the token cannot write (for example on fork PRs). The logic is the stdlib-only
  `celesta.github_comment` module, also runnable as `python -m celesta.github_comment`.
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
- `docs/gate-guide.md`: step-by-step guide to adopting the gate in another repository, from
  per-sample result files and a starter `celesta.yml` to a shadow-mode workflow, pinning the
  action, making the check required, and troubleshooting. A test keeps its workflow and config
  snippets valid against `action.yml` and `GateConfig`, and runs its Python snippet.
- `docs/blog/why-ship-gates-need-statistics.md`: launch write-up on why release gates need
  statistics. Simulations show a "mean went up" rule shipping a 4-point regression 20.5% of
  the time on 25 tasks (the bootstrap gate: 1%), SPRT stopping a regressed canary after ~14
  requests instead of 200, and the `noisy_judge_v1` judge shrinking every true regression by
  about 30%. Its code blocks run in CI. New `Blog` section in the docs navigation.

### Changed
- `GateThresholds` now rejects unknown fields and out-of-range values (for example
  `min_pass_rate` outside [0, 1] or a negative `max_regression`) instead of ignoring or
  accepting them.
- Ship-gate playground: the import, "how it works" and shortcut windows all open at one size
  (720 × 680 on desktop, nearly full screen on phones); long content scrolls inside.
- Ship-gate playground: the three "how it works" cards are always the same height, side by
  side or stacked, with their text centred.
- The live playground at https://celesta-studio.netlify.app/ is linked from the README, the docs home page, the docs
  navigation and the launch post, and the page declares it as its canonical address.
- Ship-gate playground redesign: warm editorial look (self-hosted Fraunces and Geist, no
  third-party font requests), a three-step "how it works" strip, a verdict tile coloured by the
  decision with key numbers (change, 95% interval, pass rate, cases), a "what would change
  this" estimate of how many more cases a thin-evidence hold needs (`moreCasesNeeded`, with
  tests), drag-and-drop CSV input, a CSV template, threshold reset and plainer threshold labels,
  links to the docs, and phone layout fixes. Checked with axe-core (no WCAG A/AA violations
  in light or dark mode). `netlify.toml` now skips builds when nothing the site serves changed.
- Ship-gate playground is now a full app: dark by default with a remembered light/dark
  toggle; an import window that maps any column names (`inferColumns`), rescales 0–100 scores,
  lists bad rows and previews what the gate will read (`readCases`); per-slice paired
  intervals with flags (`sliceBreakdown`); the cases that moved most (`topMovers`); a
  verdict-by-floor sensitivity strip; Strict/Balanced/Lenient presets; JSON export
  (`decisionJson`) beside the Markdown memo; "how the gate decides" and keyboard-shortcut
  windows; toasts. Sample CSVs gain a `slice` column (verdicts unchanged). Lighthouse:
  accessibility, best practices and SEO 100.

## [0.2.1] - 2026-12-12

### Added
- Ship-gate playground (`playground/`): a static page that runs the promotion gate and judge
  calibration in the browser, with four synthetic scenarios, a bootstrap chart, a copyable
  decision memo and share links. A CI job checks its verdicts against the Python package.
  `netlify.toml` publishes it.
- `examples/calibration_noisy_judge.py`: judge calibration demo on the public `noisy_judge_v1`
  set. Reports raw agreement, Cohen's kappa, ECE and false-pass/false-fail rates with row-level
  bootstrap 95% CIs, annotator-vs-annotator kappa for context, per-slice metrics and the
  reliability diagram (Markdown table, plus an optional PNG via `--plot`). The judge comes out
  not trustworthy (false-pass 21.2%), and the docs say so.
- `python benchmarks/run_benchmarks.py --check`: reruns every benchmark without writing and
  exits 1, listing each changed, missing or new metric, if the results drift from the committed
  `results.json` (absolute tolerance `1e-5`, configurable with `--tolerance`). A new
  `benchmarks` CI job runs it, plus `build_noisy_dataset.py --check`, on every push and PR.
- `docs/statistics.md`: concepts page on the paired bootstrap CI, Wald's SPRT and ECE, with the
  formulas as implemented, how the gate uses each one, and their assumptions and caveats. Its
  worked examples run in CI. The docs site now loads MathJax so formulas render.

### Changed
- `benchmarks/run_benchmarks.py` imports matplotlib lazily with the headless `Agg` backend and
  takes an output directory for its plots.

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
