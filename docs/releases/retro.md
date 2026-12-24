# Retro: release decisions so far

Written 2026-12-23 and updated 2026-12-24, covering every celesta release to date (0.1.0,
0.2.0 and 0.2.1) and the release-scope decisions made around them. It draws only on the repository record: the
[changelog](https://github.com/svdesilva/celesta/blob/main/CHANGELOG.md), the release
notes, the history of `.github/BACKLOG.md` and merged pull requests. It will be revised
for the v0.5.0 launch (backlog item 38), when 0.3.0 and the Studio go/no-go can be added.

## Releases at a glance

| Release | Date | What was decided | Ship-gate evidence |
|---|---|---|---|
| 0.1.0 | 2026-11-28 | Publish the six primitives (traces, rubrics, policies, calibration, gates, adapters) and the CLI as a first public release. | None recorded |
| [0.2.0](v0.2.0.md) | 2026-12-09 | Ship the v0.1.1 hygiene work together with real-trace import and the public benchmark set as one minor release, instead of a separate 0.1.1. | None recorded |
| [0.2.1](v0.2.1.md) | 2026-12-12 | Ship items 12–14 and the browser playground as a patch release with no API change. | None recorded |

None of these releases went through a celesta ship gate. That is the main finding of this retro;
see [What to change](#what-to-change).

## Decision log

### 1. Fix the example's credibility before adding features

Before 0.1.1 work started, the end-to-end example reported a bootstrap interval of zero
width and a judge kappa of exactly 1.000, because its scores and calibration pairs were too
clean. Both were scheduled first: item 02 gave the example noisy per-sample scores and item
03a gave the calibration pairs realistic judge/human disagreement (backlog reorder, PR #3).
Each fix came with a test (CI width > 0, kappa < 1.0), so the demo cannot quietly go back to
looking perfect.

### 2. Fold v0.1.1 into v0.2.0

Items 01–07a (badges, API reference, adapter coverage, templates, ADR 0001, the neutral
example) and items 09–11 (OpenTelemetry and Langfuse import, `noisy_judge_v1`) all merged on
2026-12-09 as PRs #1–#11. They were released together as 0.2.0 the same day, and backlog
item 08 was closed as "shipped together with 09–11 as v0.2.0". There is no 0.1.1 tag.

### 3. Roll items 12–14 into 0.2.1

The calibration demo on the noisy set (12), the benchmark drift check in CI (13) and the
statistics concepts page (14) merged after the 0.2.0 tag, so they were assigned to a 0.2.1
patch release (item 15a). The release PR, #16, was opened on 2026-12-12 and merged on
2026-12-24. In the meantime the launch post and the playground redesign merged to `main`,
and they ended up in the 0.2.1 changelog section, which keeps its 2026-12-12 date. As of
2026-12-24 there is no `v0.2.1` tag.

### 4. Gate publishing behind repository switches

The release workflow builds and smoke-tests the sdist and wheel on every `v*` tag but only
publishes to PyPI once the `PYPI_PUBLISH` variable is set; the docs workflow builds with
`mkdocs --strict` on every push but only deploys once `DOCS_DEPLOY` is set. This kept `main`
green before the trusted publisher and GitHub Pages were configured. The 0.2.0 release
notes install from the git tag.

### 5. Defer celesta Studio

The v0.4.0 Studio items were marked deferred in PR #3, on the reasoning that Studio is large
and lower-leverage than the v0.3.0 GitHub Action. The go/no-go is set for after v0.3.0,
once the Action has real users.

### 6. Ship a browser playground outside the backlog

A static ship-gate playground (PR #15, 2026-12-11; expanded in PRs #31 and #33) ports
`PromotionGate` and `JudgeCalibrator` to dependency-free JavaScript. A CI parity job checks
its verdicts and numbers against the Python package, so the playground cannot drift from the
gate it demonstrates. It is not Studio and does not change the Studio decision.

## What went well

- **Credibility first.** The two fixes in decision 1 landed before any new feature, each
  with a regression test.
- **Docs that run.** API snippets, the statistics page and the launch post execute in CI,
  and `run_benchmarks.py --check` fails the build if benchmark numbers drift.
- **Small, reviewable changes.** 0.2.0 was eleven focused PRs, one backlog item each.

## What to change

- **Gate celesta's own releases.** celesta has never recorded a ship decision for itself.
  The dogfood gate (#22) and the decision archive (#23) are open; the first archived
  decision should be 0.3.0's (item 24), and this retro should read from that archive at
  v0.5.0.
- **Keep the review queue short.** The v0.3.0 work was built as a chain of stacked PRs
  (#17 onward), and the 0.2.1 release sat behind it for twelve days. Stacks deeper than two
  or three PRs are slow to review and need every base re-merged after each merge; reviewing
  from the root of a stack first unblocks the most.
- **Date a release when it ships.** 0.2.1 waited twelve days for review, picked up work
  that merged after its notes were written, and kept the date the release PR was opened.
  Setting the date when the release is merged and tagged, and tagging promptly, keeps the
  changelog matching what users can install.
