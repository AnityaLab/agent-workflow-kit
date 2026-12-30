"""Unit and CLI integration tests for AnityaLab Agent Workflow Kit."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from agent_workflow_kit.bench_gate import evaluate_break_even, run_bench_gate
from agent_workflow_kit.context_pack import pack_context
from agent_workflow_kit.verify_gate import run_verify_gate
from agent_workflow_kit.workflow_dag import DagNodeSpec, run_dag


class TestBenchGate(unittest.TestCase):
    def test_proceed_below_threshold(self) -> None:
        decision, total, _, _ = evaluate_break_even(slice_seconds=2.0, total_slices=40, parallelism=2)
        self.assertEqual(decision, "PROCEED")
        self.assertAlmostEqual(total, 40.0)

    def test_optimize_first_beats_waiting(self) -> None:
        decision, total, fast, _ = evaluate_break_even(
            slice_seconds=15.0, total_slices=100, parallelism=1, optimize_budget_seconds=300.0, assumed_speedup=5.0
        )
        self.assertEqual(decision, "OPTIMIZE_FIRST")
        self.assertAlmostEqual(total, 1500.0)
        self.assertAlmostEqual(fast, 600.0)

    def test_run_bench_gate_executes_command(self) -> None:
        report = run_bench_gate([sys.executable, "-c", "print('ok')"], total_slices=10, parallelism=2)
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(report.decision, "PROCEED")

    def test_run_bench_gate_aborts_on_failure(self) -> None:
        report = run_bench_gate([sys.executable, "-c", "import sys; sys.exit(3)"], total_slices=10)
        self.assertEqual(report.exit_code, 3)
        self.assertEqual(report.decision, "ABORT_SLICE_FAILED")


class TestContextPack(unittest.TestCase):
    def test_deterministic_hash_and_budget_enforcement(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "main.rs").write_text("fn main() { println!(\"solana\"); }\n", encoding="utf-8")
            (root / "notes.md").write_text("# Notes\n" + ("word " * 500), encoding="utf-8")
            (root / "Cargo.lock").write_text("ignored lockfile", encoding="utf-8")
            (root / "blob.bin").write_bytes(b"\x00\x01\x02\x03")

            r1 = pack_context(root, token_budget=60)
            r2 = pack_context(root, token_budget=60)
            self.assertEqual(r1.manifest_sha256, r2.manifest_sha256)
            included_paths = [f.rel_path for f in r1.included_files]
            self.assertIn("main.rs", included_paths)
            self.assertNotIn("Cargo.lock", included_paths)
            self.assertNotIn("blob.bin", included_paths)
            self.assertTrue(any("notes.md" in s for s in r1.skipped_files))


class TestVerifyGate(unittest.TestCase):
    def test_passes_clean_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
            receipt = run_verify_gate(
                root,
                test_command=f"{sys.executable} -c 'import app; assert app.add(2, 3) == 5'",
                forbidden_terms=["SECRET_LEAK_TOKEN"],
            )
            self.assertTrue(receipt.overall_passed)
            self.assertIn("PASS", receipt.to_markdown())

    def test_catches_leak_pattern(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_path = "/" + "Users" + "/alice/secret.txt"
            (root / "leak.txt").write_text(f"path={fake_path}\n", encoding="utf-8")
            receipt = run_verify_gate(root)
            self.assertFalse(receipt.overall_passed)
            leak_check = [c for c in receipt.checks if c.name == "hygiene_leak_scan"][0]
            self.assertFalse(leak_check.passed)
            self.assertIn("macos_home_path", leak_check.detail)


class TestWorkflowDag(unittest.TestCase):
    def test_parallel_fanout_fanin(self) -> None:
        specs = [
            DagNodeSpec("a", f"{sys.executable} -c 'import time; time.sleep(0.08); print(1)'", []),
            DagNodeSpec("b", f"{sys.executable} -c 'import time; time.sleep(0.08); print(2)'", []),
            DagNodeSpec("join", f"{sys.executable} -c 'print(\"joined\")'", ["a", "b"]),
        ]
        trace = run_dag(specs, max_workers=2)
        self.assertEqual(trace["overall_status"], "SUCCEEDED")
        self.assertGreater(trace["parallel_speedup"], 1.1)

    def test_skips_downstream_on_failure(self) -> None:
        specs = [
            DagNodeSpec("fail_step", f"{sys.executable} -c 'import sys; sys.exit(1)'", []),
            DagNodeSpec("downstream", f"{sys.executable} -c 'print(\"never\")'", ["fail_step"]),
        ]
        trace = run_dag(specs, max_workers=2)
        self.assertEqual(trace["overall_status"], "FAILED")
        statuses = {n["id"]: n["status"] for n in trace["nodes"]}
        self.assertEqual(statuses["fail_step"], "FAILED")
        self.assertEqual(statuses["downstream"], "SKIPPED")

    def test_cycle_raises(self) -> None:
        specs = [
            DagNodeSpec("x", "echo x", ["y"]),
            DagNodeSpec("y", "echo y", ["x"]),
        ]
        with self.assertRaises(ValueError):
            run_dag(specs)


class TestCliEndToEnd(unittest.TestCase):
    def test_cli_bench_gate_json(self) -> None:
        pkg_root = Path(__file__).resolve().parent.parent
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "agent_workflow_kit",
                "bench-gate",
                "--cmd",
                f"{sys.executable} -c 'print(42)'",
                "--slices",
                "20",
                "--parallelism",
                "4",
            ],
            cwd=str(pkg_root),
            capture_output=True,
            text=True,
            check=True,
        )
        data = json.loads(proc.stdout)
        self.assertEqual(data["decision"], "PROCEED")
        self.assertEqual(data["exit_code"], 0)


if __name__ == "__main__":
    unittest.main()
