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

## Design Principles

1. **Orthogonal, composable primitives** — keep `traces`, `rubrics`, `policies`, `calibration`, and `gates` decoupled and interoperable.
2. **Statistical honesty** — never emit a point estimate without uncertainty bounds or sample-size awareness when making ship recommendations.
3. **Strict typing & small functions** — all public APIs must pass `mypy --strict` and have clear docstrings.
