"""Witness-verified post-agent quality and hygiene gate.

Never accept an AI agent's verbal claim that "everything works and is clean."
Run deterministic local checks (tests, leak/secret scanner, deliverable budget)
and emit a machine-readable verification receipt.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Sequence

DEFAULT_LEAK_PATTERNS: dict[str, str] = {
    "private_key_header": r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----",
    "aws_access_key": r"\bAKIA[0-9A-Z]{16}\b",
    "generic_api_token": r"(?:sk-[A-Za-z0-9]{24,}|ghp_[A-Za-z0-9]{30,})",
    "macos_home_path": r"/Users/[a-zA-Z0-9._-]+/",
    "linux_home_path": r"/home/[a-zA-Z0-9._-]+/",
}

SKIP_DIRS = {".git", "__pycache__", "node_modules", "target", ".venv", "venv"}


@dataclass
class CheckResult:
    name: str
    passed: bool
    detail: str
    duration_ms: float = 0.0


@dataclass
class VerificationReceipt:
    target_dir: str
    overall_passed: bool
    timestamp_utc: str
    checks: list[CheckResult] = field(default_factory=list)

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)

    def to_markdown(self) -> str:
        badge = "PASS" if self.overall_passed else "FAIL"
        lines = [
            f"# Verification Receipt — [{badge}]",
            f"- **Target:** `{self.target_dir}`",
            f"- **Timestamp (UTC):** `{self.timestamp_utc}`",
            "",
            "| Gate | Status | Duration | Detail |",
            "| --- | :---: | ---: | --- |",
        ]
        for c in self.checks:
            st = "PASS" if c.passed else "FAIL"
            lines.append(f"| `{c.name}` | **{st}** | {c.duration_ms:.1f} ms | {c.detail} |")
        return "\n".join(lines) + "\n"


def scan_for_leaks(
    target_dir: str | Path,
    extra_forbidden_terms: Sequence[str] = (),
    exclude_filenames: Sequence[str] = (),
) -> tuple[bool, list[str]]:
    """Scan UTF-8 files in target_dir for secrets, host paths, or banned terms."""
    root = Path(target_dir).resolve()
    compiled = [(k, re.compile(pat)) for k, pat in DEFAULT_LEAK_PATTERNS.items()]
    for term in extra_forbidden_terms:
        if term:
            compiled.append((f"forbidden:{term}", re.compile(re.escape(term))))

    excluded = set(exclude_filenames)
    hits: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for fname in sorted(filenames):
            if fname in excluded:
                continue
            full = Path(dirpath) / fname
            rel = full.relative_to(root).as_posix()
            try:
                raw = full.read_bytes()
            except OSError:
                continue
            if b"\x00" in raw[:2048]:
                continue
            text = raw.decode("utf-8", errors="ignore")
            for lineno, line in enumerate(text.splitlines(), 1):
                for label, rx in compiled:
                    if rx.search(line):
                        hits.append(f"{rel}:{lineno} [{label}]")
    return len(hits) == 0, hits


def run_verify_gate(
    target_dir: str | Path,
    test_command: str | None = None,
    forbidden_terms: Sequence[str] = (),
    max_files: int = 200,
    exclude_leak_scan: Sequence[str] = (),
) -> VerificationReceipt:
    """Execute all verification gates and return a structured receipt."""
    root = Path(target_dir).resolve()
    checks: list[CheckResult] = []

    # Gate 1: Deliverable file count sanity check
    t0 = time.perf_counter()
    file_count = 0
    for _, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        file_count += len(filenames)
    dt = (time.perf_counter() - t0) * 1000.0
    checks.append(
        CheckResult(
            name="file_budget",
            passed=(0 < file_count <= max_files),
            detail=f"{file_count} files (budget: 1..{max_files})",
            duration_ms=round(dt, 2),
        )
    )

    # Gate 2: Secret, host-path, and forbidden-term leak scan
    t0 = time.perf_counter()
    clean, hits = scan_for_leaks(root, forbidden_terms, exclude_leak_scan)
    dt = (time.perf_counter() - t0) * 1000.0
    detail = "0 leaks detected" if clean else f"{len(hits)} hit(s): " + ", ".join(hits[:5])
    checks.append(
        CheckResult(
            name="hygiene_leak_scan",
            passed=clean,
            detail=detail,
            duration_ms=round(dt, 2),
        )
    )

    # Gate 3: Optional deterministic test execution
    if test_command:
        t0 = time.perf_counter()
        proc = subprocess.run(
            test_command,
            shell=True,
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=120,
        )
        dt = (time.perf_counter() - t0) * 1000.0
        out_tail = (proc.stdout + "\n" + proc.stderr).strip().splitlines()
        summary = out_tail[-1] if out_tail else f"exit={proc.returncode}"
        checks.append(
            CheckResult(
                name="test_suite",
                passed=(proc.returncode == 0),
                detail=f"exit={proc.returncode} | {summary[:120]}",
                duration_ms=round(dt, 2),
            )
        )

    overall = all(c.passed for c in checks)
    ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    return VerificationReceipt(
        target_dir=root.name,
        overall_passed=overall,
        timestamp_utc=ts,
        checks=checks,
    )
