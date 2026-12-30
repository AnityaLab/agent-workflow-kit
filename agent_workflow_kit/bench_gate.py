"""Benchmark-first batch gate implementing the 5-Minute Break-Even Rule.

Before launching any multi-slice agent or compute batch (backtests, repo scans,
ETL jobs, test matrices), measure one unit slice, extrapolate wall-clock time,
and decide programmatically whether to run as-is or optimize first.
"""

from __future__ import annotations

import json
import subprocess
import time
from dataclasses import asdict, dataclass
from typing import Sequence


@dataclass(frozen=True)
class BenchGateReport:
    command: str
    slice_seconds: float
    total_slices: int
    parallelism: int
    extrapolated_total_seconds: float
    optimize_budget_seconds: float
    assumed_speedup: float
    fast_rerun_seconds: float
    decision: str
    reason: str
    exit_code: int


def evaluate_break_even(
    slice_seconds: float,
    total_slices: int,
    parallelism: int = 1,
    optimize_budget_seconds: float = 300.0,
    assumed_speedup: float = 4.0,
    threshold_seconds: float = 300.0,
) -> tuple[str, float, float, str]:
    """Pure decision math for the 5-Minute Break-Even Rule."""
    if total_slices <= 0:
        raise ValueError("total_slices must be >= 1")
    if parallelism <= 0:
        raise ValueError("parallelism must be >= 1")
    if assumed_speedup <= 1.0:
        raise ValueError("assumed_speedup must be > 1.0")

    waves = (total_slices + parallelism - 1) // parallelism
    extrapolated = slice_seconds * waves
    fast_total = optimize_budget_seconds + (extrapolated / assumed_speedup)

    if extrapolated <= threshold_seconds:
        return (
            "PROCEED",
            extrapolated,
            fast_total,
            f"Projected {extrapolated:.1f}s <= {threshold_seconds:.0f}s threshold; run batch directly.",
        )

    if fast_total < extrapolated:
        saved = extrapolated - fast_total
        return (
            "OPTIMIZE_FIRST",
            extrapolated,
            fast_total,
            (
                f"Projected {extrapolated:.1f}s exceeds {threshold_seconds:.0f}s threshold. "
                f"Investing {optimize_budget_seconds:.0f}s for a {assumed_speedup:.1f}x speedup "
                f"finishes in {fast_total:.1f}s (saves ~{saved:.1f}s)."
            ),
        )

    return (
        "PROCEED_WITH_CHECKPOINTS",
        extrapolated,
        fast_total,
        (
            f"Projected {extrapolated:.1f}s exceeds threshold, but {optimize_budget_seconds:.0f}s "
            f"optimization does not beat wall-clock ({fast_total:.1f}s); run with checkpoints."
        ),
    )


def run_bench_gate(
    command: Sequence[str] | str,
    total_slices: int,
    parallelism: int = 1,
    optimize_budget_seconds: float = 300.0,
    assumed_speedup: float = 4.0,
    threshold_seconds: float = 300.0,
    timeout_seconds: float = 120.0,
) -> BenchGateReport:
    """Execute one benchmark slice and return a structured decision report."""
    use_shell = isinstance(command, str)
    cmd_str = command if use_shell else " ".join(command)

    t0 = time.perf_counter()
    proc = subprocess.run(
        command,
        shell=use_shell,
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
    )
    elapsed = time.perf_counter() - t0

    if proc.returncode != 0:
        return BenchGateReport(
            command=cmd_str,
            slice_seconds=round(elapsed, 4),
            total_slices=total_slices,
            parallelism=parallelism,
            extrapolated_total_seconds=0.0,
            optimize_budget_seconds=optimize_budget_seconds,
            assumed_speedup=assumed_speedup,
            fast_rerun_seconds=0.0,
            decision="ABORT_SLICE_FAILED",
            reason=f"Single-slice benchmark failed with exit code {proc.returncode}: {proc.stderr.strip()[:200]}",
            exit_code=proc.returncode,
        )

    decision, extrapolated, fast_total, reason = evaluate_break_even(
        slice_seconds=elapsed,
        total_slices=total_slices,
        parallelism=parallelism,
        optimize_budget_seconds=optimize_budget_seconds,
        assumed_speedup=assumed_speedup,
        threshold_seconds=threshold_seconds,
    )
    return BenchGateReport(
        command=cmd_str,
        slice_seconds=round(elapsed, 4),
        total_slices=total_slices,
        parallelism=parallelism,
        extrapolated_total_seconds=round(extrapolated, 2),
        optimize_budget_seconds=optimize_budget_seconds,
        assumed_speedup=assumed_speedup,
        fast_rerun_seconds=round(fast_total, 2),
        decision=decision,
        reason=reason,
        exit_code=0,
    )


def format_report_json(report: BenchGateReport) -> str:
    return json.dumps(asdict(report), indent=2)
