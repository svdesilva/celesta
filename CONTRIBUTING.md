# Contributing to celesta

Thank you for your interest in contributing to `celesta`!

## Development Setup

We use `uv` for fast, reproducible dependency management:

```bash
git clone https://github.com/svdesilva/celesta.git
cd celesta
uv venv
source .venv/bin/activate
uv pip install -e ".[dev,docs]"
```

## Quality Checks

Before opening a pull request, run the full verification suite:

```bash
ruff check src tests examples benchmarks
ruff format --check src tests examples benchmarks
mypy src
pytest --cov=celesta
```

## Issues and Pull Requests

Open issues with the **Bug report** or **Feature request** form so maintainers get a
reproduction and version details up front. Pull requests are pre-filled with a
What / Why / How tested template; keep each PR to one concern and link the issue it
closes with `Closes #<number>`.

## Releasing

Releases are published to PyPI by `.github/workflows/release.yml` using
[trusted publishing](https://docs.pypi.org/trusted-publishers/), so no PyPI API token is
stored in the repository.

1. Bump the version in both `pyproject.toml` and `src/celesta/__init__.py`, and move the
   `Unreleased` CHANGELOG entries under the new version.
   In the same PR, archive the dogfood gate's decision memo for the new version with
   `python examples/dogfood/archive_decision.py` (it writes `docs/decisions/vX.Y.Z.md` and
   `.json` and regenerates the index). A HOLD is archived as a HOLD.
2. Merge that change to `main`, then tag it and push the tag:

   ```bash
   git tag v0.1.1
   git push origin v0.1.1
   ```

3. The workflow checks that the tag matches both version strings, builds the sdist and
   wheel with `uv build`, smoke-tests the wheel, and publishes from the `pypi`
   environment.

One-time setup, done by a maintainer before the first release: on PyPI, add a trusted
publisher for `svdesilva/celesta` with workflow `release.yml` and environment `pypi`
(a "pending publisher" works before the project exists on PyPI), and create a GitHub
environment named `pypi` in the repository settings.

## Design Principles

1. **Orthogonal, composable primitives** — keep `traces`, `rubrics`, `policies`, `calibration`, and `gates` decoupled and interoperable.
2. **Statistical honesty** — never emit a point estimate without uncertainty bounds or sample-size awareness when making ship recommendations.
3. **Strict typing & small functions** — all public APIs must pass `mypy --strict` and have clear docstrings.
