"""Unified CLI for AnityaLab's Agent Workflow Kit."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from .bench_gate import format_report_json, run_bench_gate
from .context_pack import pack_context
from .verify_gate import run_verify_gate
from .workflow_dag import load_dag_file, run_dag


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agent-workflow-kit",
        description="Deterministic guardrails for multi-agent engineering pipelines (AnityaLab).",
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)

    # 1. bench-gate
    p_bg = sub.add_parser("bench-gate", help="Benchmark 1 slice and apply the 5-Minute Break-Even Rule.")
    p_bg.add_argument("--cmd", required=True, help="Single-slice benchmark shell command.")
    p_bg.add_argument("--slices", type=int, required=True, help="Total number of slices in the full batch.")
    p_bg.add_argument("--parallelism", type=int, default=1, help="Concurrent workers planned for the batch.")
    p_bg.add_argument("--speedup", type=float, default=4.0, help="Expected speedup from a 5-min optimization.")
    p_bg.add_argument("--threshold", type=float, default=300.0, help="Wall-clock threshold in seconds (default 300s).")

    # 2. context-pack
    p_cp = sub.add_parser("context-pack", help="Pack a repository into a deterministic token-budgeted bundle.")
    p_cp.add_argument("--root", default=".", help="Repository root directory.")
    p_cp.add_argument("--budget", type=int, default=24000, help="Maximum estimated token budget.")
    p_cp.add_argument("--out", default="", help="Optional output markdown file path.")

    # 3. verify-gate
    p_vg = sub.add_parser("verify-gate", help="Run post-agent tests + leak scan and emit a verification receipt.")
    p_vg.add_argument("--target", default=".", help="Directory to verify.")
    p_vg.add_argument("--test-cmd", default="", help="Optional test command to execute inside target.")
    p_vg.add_argument("--forbid", action="append", default=[], help="Extra forbidden string to scan for (repeatable).")
    p_vg.add_argument("--exclude-scan", action="append", default=[], help="Filename to exclude from leak scan.")
    p_vg.add_argument("--format", choices=["json", "markdown"], default="markdown", help="Receipt output format.")

    # 4. run-dag
    p_dag = sub.add_parser("run-dag", help="Run a parallel fan-out/fan-in workflow DAG JSON spec.")
    p_dag.add_argument("--spec", required=True, help="Path to workflow DAG JSON file.")
    p_dag.add_argument("--cwd", default=".", help="Working directory for DAG tasks.")
    p_dag.add_argument("--workers", type=int, default=4, help="Max concurrent workers.")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.subcommand == "bench-gate":
        report = run_bench_gate(
            command=args.cmd,
            total_slices=args.slices,
            parallelism=args.parallelism,
            assumed_speedup=args.speedup,
            threshold_seconds=args.threshold,
        )
        print(format_report_json(report))
        return 0 if report.exit_code == 0 else 1

    if args.subcommand == "context-pack":
        res = pack_context(args.root, token_budget=args.budget)
        if args.out:
            Path(args.out).write_text(res.bundle_markdown, encoding="utf-8")
            print(
                json.dumps(
                    {
                        "manifest_sha256": res.manifest_sha256,
                        "included_files": len(res.included_files),
                        "skipped_files": len(res.skipped_files),
                        "used_tokens": res.used_tokens,
                        "token_budget": res.token_budget,
                        "output": args.out,
                    },
                    indent=2,
                )
            )
        else:
            print(res.bundle_markdown)
        return 0

    if args.subcommand == "verify-gate":
        receipt = run_verify_gate(
            target_dir=args.target,
            test_command=args.test_cmd or None,
            forbidden_terms=args.forbid,
            exclude_leak_scan=args.exclude_scan,
        )
        print(receipt.to_json() if args.format == "json" else receipt.to_markdown())
        return 0 if receipt.overall_passed else 1

    if args.subcommand == "run-dag":
        specs = load_dag_file(args.spec)
        trace = run_dag(specs, cwd=args.cwd, max_workers=args.workers)
        print(json.dumps(trace, indent=2))
        return 0 if trace["overall_status"] == "SUCCEEDED" else 1

    return 2


if __name__ == "__main__":
    sys.exit(main())
