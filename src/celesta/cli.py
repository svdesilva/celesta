"""Command-line interface for celesta trace, calibration, policy, and ship-gate checks."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from rich.console import Console
from rich.table import Table

from celesta import __version__
from celesta.calibration import CalibrationPair, JudgeCalibrator
from celesta.policies import PolicyEngine, PolicySet
from celesta.traces import TraceGraph


def _cmd_trace(args: argparse.Namespace, console: Console) -> int:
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


def _cmd_calibrate(args: argparse.Namespace, console: Console) -> int:
    raw = json.loads(Path(args.pairs_json).read_text(encoding="utf-8"))
    pairs = [CalibrationPair.model_validate(item) for item in raw]
    calibrator = JudgeCalibrator(pass_threshold=args.threshold)
    report = calibrator.evaluate(pairs)

    status = "[green]TRUSTWORTHY[/green]" if report.is_trustworthy else "[red]UNTRUSTWORTHY[/red]"
    console.print(
        f"Judge Calibration (n={report.sample_count}): {status} | "
        f"kappa={report.cohens_kappa:.3f} | rho={report.spearman_rho:.3f} | "
        f"ECE={report.ece:.3f} | false_pass={report.false_pass_rate:.1%}"
    )
    for warning in report.warnings:
        console.print(f"  [yellow]warning:[/yellow] {warning}")
    return 0 if report.is_trustworthy else 1


def build_parser() -> argparse.ArgumentParser:
    """Create the root CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="celesta",
        description="Composable trace diagnostics, calibrated evals, policy guardrails, and ship gates.",
    )
    parser.add_argument("--version", action="version", version=f"celesta {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    trace_p = sub.add_parser("trace", help="Diagnose JSONL execution traces.")
    trace_p.add_argument("jsonl_path", type=Path, help="Path to JSONL trace spans.")

    policy_p = sub.add_parser("policy", help="Audit traces against a YAML PolicySet.")
    policy_p.add_argument("policy_yaml", type=Path, help="Path to YAML policy file.")
    policy_p.add_argument("jsonl_path", type=Path, help="Path to JSONL trace spans.")

    cal_p = sub.add_parser("calibrate", help="Evaluate judge-vs-human calibration from JSON pairs.")
    cal_p.add_argument(
        "pairs_json", type=Path, help="Path to JSON list of CalibrationPair objects."
    )
    cal_p.add_argument("--threshold", type=float, default=0.75, help="Binary pass threshold.")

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
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
