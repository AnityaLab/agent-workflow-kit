"""Lightweight parallel DAG orchestrator for agent and tool pipelines.

Executes independent stages concurrently (fan-out) and synchronizes dependencies
before downstream synthesis stages (fan-in), with per-node timeouts and retries.
"""

from __future__ import annotations

import concurrent.futures
import json
import subprocess
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


@dataclass
class DagNodeSpec:
    id: str
    command: str
    depends_on: list[str]
    timeout_seconds: float = 60.0
    retries: int = 0


@dataclass
class NodeExecution:
    id: str
    status: str
    exit_code: int
    attempts: int
    duration_ms: float
    stdout_preview: str
    stderr_preview: str


def _validate_dag(nodes: dict[str, DagNodeSpec]) -> None:
    for nid, spec in nodes.items():
        for dep in spec.depends_on:
            if dep not in nodes:
                raise ValueError(f"Node '{nid}' depends on unknown node '{dep}'")
    # Kahn's cycle check
    indeg = {nid: len(spec.depends_on) for nid, spec in nodes.items()}
    ready = [nid for nid, d in indeg.items() if d == 0]
    visited = 0
    while ready:
        cur = ready.pop()
        visited += 1
        for nid, spec in nodes.items():
            if cur in spec.depends_on:
                indeg[nid] -= 1
                if indeg[nid] == 0:
                    ready.append(nid)
    if visited != len(nodes):
        raise ValueError("Cycle detected in workflow DAG")


def _run_node(spec: DagNodeSpec, cwd: str) -> NodeExecution:
    t0 = time.perf_counter()
    attempts = 0
    last_rc = -1
    last_out = ""
    last_err = ""

    while attempts <= spec.retries:
        attempts += 1
        try:
            proc = subprocess.run(
                spec.command,
                shell=True,
                cwd=cwd,
                capture_output=True,
                text=True,
                timeout=spec.timeout_seconds,
            )
            last_rc = proc.returncode
            last_out = proc.stdout.strip()[:240]
            last_err = proc.stderr.strip()[:240]
            if last_rc == 0:
                dt = (time.perf_counter() - t0) * 1000.0
                return NodeExecution(spec.id, "SUCCEEDED", 0, attempts, round(dt, 2), last_out, last_err)
        except subprocess.TimeoutExpired:
            last_rc = 124
            last_err = f"Timed out after {spec.timeout_seconds}s"

    dt = (time.perf_counter() - t0) * 1000.0
    return NodeExecution(spec.id, "FAILED", last_rc, attempts, round(dt, 2), last_out, last_err)


def run_dag(specs: list[DagNodeSpec], cwd: str | Path = ".", max_workers: int = 4) -> dict[str, Any]:
    """Execute a validated DAG in parallel waves and return a structured trace."""
    nodes = {s.id: s for s in specs}
    _validate_dag(nodes)

    t_start = time.perf_counter()
    results: dict[str, NodeExecution] = {}
    remaining = set(nodes.keys())
    cwd_str = str(Path(cwd).resolve())

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        while remaining:
            failed_ids = {k for k, v in results.items() if v.status != "SUCCEEDED"}
            # Skip any node whose dependency failed
            skipped_now = []
            for nid in list(remaining):
                if any(dep in failed_ids for dep in nodes[nid].depends_on):
                    results[nid] = NodeExecution(nid, "SKIPPED", -1, 0, 0.0, "", "Upstream dependency failed")
                    skipped_now.append(nid)
            for nid in skipped_now:
                remaining.remove(nid)

            ready = [
                nid
                for nid in sorted(remaining)
                if all(dep in results and results[dep].status == "SUCCEEDED" for dep in nodes[nid].depends_on)
            ]
            if not ready:
                break

            futures = {pool.submit(_run_node, nodes[nid], cwd_str): nid for nid in ready}
            for fut in concurrent.futures.as_completed(futures):
                nid = futures[fut]
                results[nid] = fut.result()
                remaining.remove(nid)

    wall_ms = (time.perf_counter() - t_start) * 1000.0
    serial_ms = sum(r.duration_ms for r in results.values())
    all_ok = all(r.status == "SUCCEEDED" for r in results.values())
    return {
        "overall_status": "SUCCEEDED" if all_ok else "FAILED",
        "wall_clock_ms": round(wall_ms, 2),
        "sum_node_ms": round(serial_ms, 2),
        "parallel_speedup": round(serial_ms / wall_ms, 2) if wall_ms > 0 else 1.0,
        "nodes": [asdict(results[s.id]) for s in specs],
    }


def load_dag_file(path: str | Path) -> list[DagNodeSpec]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    specs = []
    for item in data["nodes"]:
        specs.append(
            DagNodeSpec(
                id=item["id"],
                command=item["command"],
                depends_on=list(item.get("depends_on", [])),
                timeout_seconds=float(item.get("timeout_seconds", 60.0)),
                retries=int(item.get("retries", 0)),
            )
        )
    return specs
