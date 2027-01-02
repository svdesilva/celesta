"""Command-line interface for celesta trace, calibration, policy, and ship-gate checks."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, ValidationError
from rich.console import Console
from rich.table import Table

from celesta import __version__
from celesta.calibration import (
    CalibrationPair,
    CalibrationReport,
    JudgeCalibrator,
    RaterAgreement,
)
from celesta.gates import GateConfig, GateDecision, PromotionGate, format_config_errors
from celesta.policies import PolicyEngine, PolicySet
from celesta.rubrics import EvalResult
from celesta.traces import TraceDiff, TraceGraph, diff_traces


def _cmd_trace(args: argparse.Namespace, console: Console) -> int:
    if args.diff is not None:
        return _cmd_trace_diff(args, console)
    graphs = TraceGraph.from_jsonl(args.jsonl_path)
    table = Table(title=f"celesta trace diagnostics ({len(graphs)} trace(s))")
    table.add_column("Trace ID", style="cyan")
    table.add_column("Spans", justify="right")
    table.add_column("Crit Path (ms)", justify="right")
    table.add_column("Tokens", justify="right")
    table.add_column("Cost ($)", justify="right")
    table.add_column("Errors", justify="right")
    table.add_column("Loops", justify="right")

    for graph in graphs:
        diag = graph.diagnose()
        tokens = diag.total_input_tokens + diag.total_output_tokens
        table.add_row(
            diag.trace_id,
            str(diag.span_count),
            f"{diag.critical_path_ms:.1f}",
            str(tokens),
            f"{diag.total_cost_usd:.4f}",
            str(diag.error_count),
            str(len(diag.loops)),
        )
    console.print(table)
    return 0


def _print_trace_diff(diff: TraceDiff, console: Console) -> None:
    table = Table(title=f"celesta trace diff ({diff.baseline.name} -> {diff.candidate.name})")
    table.add_column("Metric", style="cyan")
    table.add_column(f"{diff.baseline.name} ({diff.baseline.trace_count})", justify="right")
    table.add_column(f"{diff.candidate.name} ({diff.candidate.trace_count})", justify="right")
    table.add_column("Delta", justify="right")
    table.add_column("Change", justify="right")
    for m in diff.metrics:
        table.add_row(
            m.name,
            m.format(m.baseline),
            m.format(m.candidate),
            m.format(m.delta, signed=True),
            "n/a" if m.relative is None else f"{m.relative:+.1%}",
        )
    console.print(table)
    if diff.tool_calls:
        tools = Table(title="Tool calls per trace")
        tools.add_column("Tool", style="cyan")
        tools.add_column(diff.baseline.name, justify="right")
        tools.add_column(diff.candidate.name, justify="right")
        tools.add_column("Delta", justify="right")
        for t in diff.tool_calls:
            tools.add_row(
                t.tool,
                f"{t.baseline_per_trace:.2f}",
                f"{t.candidate_per_trace:.2f}",
                f"{t.delta_per_trace:+.2f}",
            )
        console.print(tools)


def _cmd_trace_diff(args: argparse.Namespace, console: Console) -> int:
    err = Console(stderr=True)
    if args.markdown == "-" and args.json == "-":
        err.print("celesta trace: --markdown and --json cannot both write to stdout.", markup=False)
        return 2
    try:
        diff = diff_traces(
            TraceGraph.from_jsonl(args.jsonl_path),
            TraceGraph.from_jsonl(args.diff),
            baseline_name=args.jsonl_path.stem,
            candidate_name=args.diff.stem,
        )
    except (OSError, ValueError, ValidationError) as exc:
        err.print(f"[red]celesta trace: {exc}[/red]", markup=True, highlight=False)
        return 2
    if args.markdown is not None:
        _write(args.markdown, diff.to_markdown())
    if args.json is not None:
        _write(args.json, json.dumps(diff.model_dump(mode="json"), indent=2) + "\n")
    if args.markdown is None and args.json is None:
        _print_trace_diff(diff, console)
    return 0


def _cmd_policy(args: argparse.Namespace, console: Console) -> int:
    policy = PolicySet.from_yaml(args.policy_yaml)
    engine = PolicyEngine(policy)
    graphs = TraceGraph.from_jsonl(args.jsonl_path)
    reports = engine.audit_batch(graphs)

    denies = sum(1 for r in reports if r.effective_action == "deny")
    approvals = sum(1 for r in reports if r.effective_action == "require_approval")
    console.print(
        f"Audited {len(reports)} trace(s) against [bold]{policy.name}[/bold]: "
        f"denies={denies}, require_approval={approvals}"
    )
    for graph, report in zip(graphs, reports, strict=True):
        if not report.allowed:
            for violation in report.violations:
                console.print(
                    f"  [{violation.action}] {graph.trace_id} -> {violation.code}: {violation.message}"
                )
    return 1 if denies > 0 else 0


class RaterScoreRecord(BaseModel):
    """One human rating in a `celesta calibrate --raters` file: who scored which sample."""

    model_config = ConfigDict(extra="ignore")

    sample_id: str
    rater: str = Field(validation_alias=AliasChoices("rater", "rater_id"))
    score: float = Field(ge=0.0, le=1.0, validation_alias=AliasChoices("score", "human_score"))


def load_rater_scores(path: Path) -> dict[str, dict[str, float]]:
    """Read ``{sample_id: {rater: score}}`` from a JSON array or JSONL of rating records."""
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        raise ValueError(f"{path}: ratings file is empty.")
    items: list[Any] = (
        json.loads(text)
        if text.startswith("[")
        else [json.loads(line) for line in text.splitlines() if line.strip()]
    )
    scores: dict[str, dict[str, float]] = {}
    for index, item in enumerate(items, start=1):
        try:
            record = RaterScoreRecord.model_validate(item)
        except ValidationError as exc:
            raise ValueError(f"{path}: record {index} is invalid: {exc}") from exc
        if record.rater in scores.get(record.sample_id, {}):
            raise ValueError(f"{path}: {record.rater!r} rated {record.sample_id!r} more than once.")
        scores.setdefault(record.sample_id, {})[record.rater] = record.score
    return scores


def _format_rater_agreement(agreement: RaterAgreement) -> str:
    fleiss = "n/a" if agreement.fleiss_kappa is None else f"{agreement.fleiss_kappa:.3f}"
    verdict = "reliable" if agreement.reliable else "unreliable"
    return (
        f"Human raters ({agreement.rater_count} raters, {agreement.sample_count} samples with "
        f">= 2 ratings): {verdict} | alpha_nominal={agreement.alpha_nominal:.3f} | "
        f"alpha_interval={agreement.alpha_interval:.3f} | fleiss_kappa={fleiss} | "
        f"raw_agreement={agreement.raw_agreement:.1%}"
    )


def _cmd_calibrate(args: argparse.Namespace, console: Console) -> int:
    raw = json.loads(Path(args.pairs_json).read_text(encoding="utf-8"))
    pairs = [CalibrationPair.model_validate(item) for item in raw]
    calibrator = JudgeCalibrator(pass_threshold=args.threshold, n_bootstrap=args.bootstrap)
    try:
        rater_scores = load_rater_scores(args.raters) if args.raters is not None else None
        report = calibrator.evaluate(pairs, rater_scores=rater_scores)
    except (OSError, ValueError) as exc:
        Console(stderr=True).print(f"celesta calibrate: {exc}", markup=False, highlight=False)
        return 2

    status = "[green]TRUSTWORTHY[/green]" if report.is_trustworthy else "[red]UNTRUSTWORTHY[/red]"
    console.print(
        f"Judge Calibration (n={report.sample_count}): {status} | "
        f"kappa={report.cohens_kappa:.3f} | rho={report.spearman_rho:.3f} | "
        f"ECE={report.ece:.3f} | false_pass={report.false_pass_rate:.1%}"
    )
    if report.rater_agreement is not None:
        console.print(
            _format_rater_agreement(report.rater_agreement), markup=False, highlight=False
        )
    if report.intervals:
        level = f"{1.0 - report.intervals[0].alpha:.0%}"
        console.print(
            f"  {level} bootstrap CI ({report.intervals[0].n_resamples} resamples): "
            + " | ".join(
                f"{iv.metric}=[{iv.ci_low:.3f}, {iv.ci_high:.3f}]" for iv in report.intervals
            ),
            markup=False,
            highlight=False,
        )
    for warning in report.warnings:
        console.print(f"  [yellow]warning:[/yellow] {warning}")
    return 0 if report.is_trustworthy else 1


class GateResultRecord(BaseModel):
    """One per-sample row of a `celesta gate` result file.

    Only ``sample_id`` and ``score`` (or ``overall_score``) are required. Without ``passed``,
    a sample passes when its score clears the config's ``pass_threshold`` and it has no veto.
    """

    model_config = ConfigDict(extra="ignore")

    sample_id: str
    score: float = Field(ge=0.0, le=1.0, validation_alias=AliasChoices("score", "overall_score"))
    passed: bool | None = None
    veto_triggered: bool = Field(
        default=False, validation_alias=AliasChoices("veto_triggered", "veto")
    )
    latency_ms: float | None = Field(default=None, ge=0.0)
    cost_usd: float | None = Field(default=None, ge=0.0)
    segment: str | None = Field(default=None, min_length=1)


def load_gate_results(path: Path) -> list[GateResultRecord]:
    """Read per-sample results from a JSON array or a JSONL file."""
    return parse_gate_results(path.read_text(encoding="utf-8"), str(path))


def parse_gate_results(text: str, source: str = "results") -> list[GateResultRecord]:
    """Parse per-sample results from JSON-array or JSONL text; ``source`` names it in errors."""
    text = text.strip()
    if not text:
        raise ValueError(f"{source}: result file is empty.")
    items: list[Any]
    if text.startswith("["):
        items = json.loads(text)
    else:
        items = [json.loads(line) for line in text.splitlines() if line.strip()]
    records: list[GateResultRecord] = []
    for index, item in enumerate(items, start=1):
        try:
            records.append(GateResultRecord.model_validate(item))
        except ValidationError as exc:
            raise ValueError(f"{source}: record {index} is invalid: {exc}") from exc
    ids = [r.sample_id for r in records]
    if len(set(ids)) != len(ids):
        raise ValueError(f"{source}: sample_id values must be unique.")
    return records


def _align(
    baseline: list[GateResultRecord], candidate: list[GateResultRecord]
) -> list[GateResultRecord]:
    """Order candidate rows like the baseline so the bootstrap pairs the same samples."""
    base_ids = [r.sample_id for r in baseline]
    by_id = {r.sample_id: r for r in candidate}
    if set(base_ids) == set(by_id):
        return [by_id[i] for i in base_ids]
    if len(baseline) == len(candidate):
        raise ValueError(
            "Baseline and candidate have the same length but different sample_ids, so they "
            "cannot be paired. Use the same sample_ids, or different lengths for an unpaired test."
        )
    return candidate


def _to_eval_results(
    records: Sequence[GateResultRecord], pass_threshold: float
) -> list[EvalResult]:
    return [
        EvalResult(
            sample_id=r.sample_id,
            rubric_name="celesta-gate",
            rubric_version="file",
            overall_score=r.score,
            passed=(
                r.passed
                if r.passed is not None
                else (r.score >= pass_threshold and not r.veto_triggered)
            ),
            veto_triggered=r.veto_triggered,
            confidence=1.0,
            criteria=[],
        )
        for r in records
    ]


def _write(target: str, text: str) -> None:
    if target == "-":
        sys.stdout.write(text)
    else:
        Path(target).write_text(text, encoding="utf-8")


def run_gate(
    config: GateConfig,
    baseline: list[GateResultRecord],
    candidate: list[GateResultRecord],
    calibration_pairs: Sequence[CalibrationPair] | None = None,
    release: str | None = None,
) -> GateDecision:
    """Run the promotion gate on parsed result rows, exactly as ``celesta gate`` does.

    Candidate rows are paired with baseline rows by ``sample_id``. ``calibration_pairs``
    adds the judge check; ``release`` overrides the config's release name.
    """
    pass_threshold = config.pass_threshold
    candidate = _align(baseline, candidate)
    calibration: CalibrationReport | None = None
    if calibration_pairs is not None:
        calibration = JudgeCalibrator(pass_threshold=pass_threshold).evaluate(calibration_pairs)
    latencies = [r.latency_ms for r in candidate if r.latency_ms is not None]
    costs = [r.cost_usd for r in candidate if r.cost_usd is not None]
    segments = {r.sample_id: r.segment for r in candidate if r.segment is not None}
    segments.update({r.sample_id: r.segment for r in baseline if r.segment is not None})
    return PromotionGate(config.thresholds).evaluate(
        release or config.release,
        _to_eval_results(baseline, pass_threshold),
        _to_eval_results(candidate, pass_threshold),
        calibration=calibration,
        candidate_latencies_ms=latencies or None,
        candidate_costs_usd=costs or None,
        segments=segments or None,
        seed=config.seed,
    )


def _config_rows(config: GateConfig) -> list[tuple[str, str, str, str, str]]:
    """``(section, key, value, source, meaning)`` for every config key.

    ``section`` is ``""`` for top-level keys and ``"thresholds"`` for the thresholds.
    """
    rows: list[tuple[str, str, str, str, str]] = []
    for name, field in GateConfig.model_fields.items():
        if name == "thresholds":
            continue
        source = "file" if name in config.model_fields_set else "default"
        rows.append(("", name, json.dumps(getattr(config, name)), source, field.description or ""))
    thresholds = config.thresholds
    for name, field in type(thresholds).model_fields.items():
        source = "file" if name in thresholds.model_fields_set else "default"
        value = json.dumps(getattr(thresholds, name))
        rows.append(("thresholds", name, value, source, field.description or ""))
    return rows


def _check_rows(config: GateConfig) -> list[tuple[str, str, str]]:
    """``(check, severity, runs)`` for every gate check under this config."""
    t = config.thresholds
    sample_size = (
        "off (min_power is null)"
        if t.min_power is None
        else "off (max_regression is 0)"
        if t.max_regression <= 0.0
        else "always"
    )
    pass_rate = "always"
    if t.correct_pass_rate_for_judge:
        pass_rate = "always; judge-corrected with --calibration"
    return [
        ("statistical_non_regression", "blocker", "always"),
        ("rubric_pass_rate", "blocker", pass_rate),
        ("sample_size", "blocker" if t.require_adequate_sample else "warning", sample_size),
        ("segment_non_regression", "blocker", "when result rows carry `segment`"),
        ("hard_veto_rate", "blocker", "always"),
        ("policy_guardrails", "blocker", "Python API only (policy_reports)"),
        (
            "judge_calibration",
            "blocker" if t.require_calibrated_judge else "warning",
            "with --calibration",
        ),
        (
            "p95_latency_budget",
            "blocker",
            "off (max_p95_latency_ms is null)"
            if t.max_p95_latency_ms is None
            else "when candidate rows carry `latency_ms`",
        ),
        (
            "mean_cost_budget",
            "blocker",
            "off (max_mean_cost_usd is null)"
            if t.max_mean_cost_usd is None
            else "when candidate rows carry `cost_usd`",
        ),
    ]


def _explain_config(config: GateConfig, source: Path, console: Console) -> None:
    console.print(f"{source}: valid gate config", markup=False, highlight=False, soft_wrap=True)
    rows = _config_rows(config)
    for section, title in (("", "Config"), ("thresholds", "thresholds")):
        table = Table(title=title)
        table.add_column("Key", style="cyan", no_wrap=True)
        table.add_column("Value", justify="right")
        table.add_column("Source")
        table.add_column("Meaning")
        for sec, key, value, origin, meaning in rows:
            if sec == section:
                table.add_row(key, value, origin, meaning)
        console.print(table)
    checks = Table(title="Gate checks")
    checks.add_column("Check", style="cyan", no_wrap=True)
    checks.add_column("Severity")
    checks.add_column("Runs")
    for name, severity, runs in _check_rows(config):
        checks.add_row(name, severity, runs)
    console.print(checks)


def _cmd_gate(args: argparse.Namespace, console: Console) -> int:
    err = Console(stderr=True)
    if args.markdown == "-" and args.json == "-":
        err.print("celesta gate: --markdown and --json cannot both write to stdout.", markup=False)
        return 2
    try:
        config = GateConfig.from_yaml(args.config)
    except ValidationError as exc:
        err.print(
            f"celesta gate: {args.config} is not a valid gate config:",
            markup=False,
            highlight=False,
            soft_wrap=True,
        )
        for line in format_config_errors(exc):
            err.print(f"  {line}", markup=False, highlight=False, soft_wrap=True)
        return 2
    except (OSError, yaml.YAMLError) as exc:
        err.print(f"[red]celesta gate: {exc}[/red]", markup=True, highlight=False)
        return 2
    if args.explain:
        _explain_config(config, args.config, console)
        return 0
    if args.baseline is None or args.candidate is None:
        err.print(
            "celesta gate: BASELINE and CANDIDATE are required unless --explain is given.",
            markup=False,
        )
        return 2
    try:
        pairs: list[CalibrationPair] | None = None
        if args.calibration is not None:
            raw = json.loads(args.calibration.read_text(encoding="utf-8"))
            pairs = [CalibrationPair.model_validate(item) for item in raw]
        decision = run_gate(
            config,
            load_gate_results(args.baseline),
            load_gate_results(args.candidate),
            calibration_pairs=pairs,
            release=args.release,
        )
    except (OSError, ValueError, ValidationError, yaml.YAMLError) as exc:
        err.print(f"[red]celesta gate: {exc}[/red]", markup=True, highlight=False)
        return 2

    markdown_target = args.markdown
    if markdown_target is None and args.json is None:
        markdown_target = "-"
    if markdown_target is not None:
        _write(markdown_target, decision.to_markdown())
    if args.json is not None:
        _write(args.json, json.dumps(decision.model_dump(mode="json"), indent=2) + "\n")

    failed = [c.name for c in decision.checks if not c.passed]
    err.print(
        f"celesta gate: {decision.verdict} for {decision.release_name} "
        f"(failed checks: {', '.join(failed) if failed else 'none'})",
        markup=False,
        highlight=False,
    )
    return 0 if decision.verdict == "SHIP" else 1


STUDIO_INSTALL_HINT = 'celesta studio needs the studio extra: pip install "celesta[studio]"'


def _cmd_studio(args: argparse.Namespace, console: Console) -> int:
    try:
        import uvicorn

        from celesta.studio import create_app
    except ImportError:
        Console(stderr=True).print(STUDIO_INSTALL_HINT, markup=False)
        return 2

    url = f"http://{args.host}:{args.port}/"
    console.print(f"celesta Studio on {url} (Ctrl+C to stop)", markup=False, highlight=False)
    if not args.no_browser:
        import threading
        import webbrowser

        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    uvicorn.run(create_app(demo=args.demo), host=args.host, port=args.port, log_level="warning")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Create the root CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="celesta",
        description="Composable trace diagnostics, calibrated evals, policy guardrails, and ship gates.",
    )
    parser.add_argument("--version", action="version", version=f"celesta {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    trace_p = sub.add_parser(
        "trace",
        help="Diagnose JSONL execution traces, or diff two trace files.",
        description=(
            "Print diagnostics for every trace in a JSONL span file. With --diff, compare the "
            "file against a second one (critical-path latency, cost, tokens, loops, errors and "
            "tool calls per trace) and print the diff, or write it with --markdown / --json."
        ),
    )
    trace_p.add_argument("jsonl_path", type=Path, help="Path to JSONL trace spans.")
    trace_p.add_argument(
        "--diff",
        metavar="CANDIDATE",
        type=Path,
        default=None,
        help="Second JSONL span file; compare it against JSONL_PATH (the baseline).",
    )
    trace_p.add_argument(
        "--markdown",
        metavar="PATH",
        default=None,
        help="With --diff: write the diff as Markdown here ('-' for stdout).",
    )
    trace_p.add_argument(
        "--json",
        metavar="PATH",
        default=None,
        help="With --diff: write the diff as JSON here ('-' for stdout).",
    )

    policy_p = sub.add_parser("policy", help="Audit traces against a YAML PolicySet.")
    policy_p.add_argument("policy_yaml", type=Path, help="Path to YAML policy file.")
    policy_p.add_argument("jsonl_path", type=Path, help="Path to JSONL trace spans.")

    cal_p = sub.add_parser("calibrate", help="Evaluate judge-vs-human calibration from JSON pairs.")
    cal_p.add_argument(
        "pairs_json", type=Path, help="Path to JSON list of CalibrationPair objects."
    )
    cal_p.add_argument("--threshold", type=float, default=0.75, help="Binary pass threshold.")
    cal_p.add_argument(
        "--raters",
        type=Path,
        default=None,
        metavar="RATINGS",
        help=(
            "JSON array or JSONL of {sample_id, rater, score} records from several human "
            "raters; reports their agreement (Krippendorff's alpha, Fleiss' kappa)."
        ),
    )
    cal_p.add_argument(
        "--bootstrap",
        type=int,
        default=0,
        metavar="N",
        help="Resamples for 95%% bootstrap CIs on kappa, ECE and the error rates (0 disables).",
    )

    gate_p = sub.add_parser(
        "gate",
        help="Decide SHIP / HOLD / ROLLBACK from a gate config and two result files.",
        description=(
            "Run the promotion gate on per-sample baseline and candidate results and emit the "
            "decision memo as Markdown and/or JSON. Exit code: 0 SHIP, 1 HOLD or ROLLBACK, "
            "2 invalid input. With --explain, only validate the config and print every "
            "effective key and which checks will run (exit 0 if valid, 2 if not)."
        ),
    )
    gate_p.add_argument("config", type=Path, help="Gate config (YAML or JSON).")
    gate_p.add_argument(
        "baseline", type=Path, nargs="?", help="Baseline results (JSON array or JSONL)."
    )
    gate_p.add_argument(
        "candidate", type=Path, nargs="?", help="Candidate results (JSON array or JSONL)."
    )
    gate_p.add_argument(
        "--explain",
        action="store_true",
        help="Validate CONFIG and print its effective keys, defaults and checks; do not run.",
    )
    gate_p.add_argument(
        "--calibration",
        type=Path,
        default=None,
        help="Optional JSON list of CalibrationPair objects for the judge_calibration check.",
    )
    gate_p.add_argument("--release", default=None, help="Release name (overrides the config).")
    gate_p.add_argument(
        "--markdown",
        metavar="PATH",
        default=None,
        help="Write the Markdown memo here ('-' for stdout; the default when --json is not set).",
    )
    gate_p.add_argument(
        "--json",
        metavar="PATH",
        default=None,
        help="Write the decision as JSON here ('-' for stdout).",
    )

    studio_p = sub.add_parser(
        "studio",
        help="Open celesta Studio, a local web app (needs the studio extra).",
        description=(
            "Start celesta Studio on this machine. It reads only the files you upload and "
            'keeps them in memory. Requires: pip install "celesta[studio]".'
        ),
    )
    studio_p.add_argument("--host", default="127.0.0.1", help="Interface to bind (default: local).")
    studio_p.add_argument("--port", type=int, default=8765, help="Port to listen on.")
    studio_p.add_argument("--no-browser", action="store_true", help="Do not open a browser window.")
    studio_p.add_argument(
        "--demo",
        action="store_true",
        help="Public-demo mode: per-visitor sessions with synthetic sample data, uploads off.",
    )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint."""
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    console = Console()

    if args.command == "trace":
        return _cmd_trace(args, console)
    if args.command == "policy":
        return _cmd_policy(args, console)
    if args.command == "calibrate":
        return _cmd_calibrate(args, console)
    if args.command == "gate":
        return _cmd_gate(args, console)
    if args.command == "studio":
        return _cmd_studio(args, console)
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
