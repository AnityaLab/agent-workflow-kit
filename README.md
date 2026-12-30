# Agent Workflow Kit (`AnityaLab`)

**Zero-dependency Python 3 deterministic guardrails for turning AI coding agents from stochastic chatbots into verifiable engineering pipelines.**

Built by **[AnityaLab](https://github.com/AnityaLab)** ([anitya.fun](https://anitya.fun) · [Anitya Tools](https://anityalab.github.io/anitya-tools/)) for **Superteam Ukraine — AI in Action: Share Your Workflows, Strategies & Setups** (`@SuperteamUA`).

---

## Why This Exists

Most AI coding workflows fail in four predictable ways:
1. **Context Rot:** Dumping entire repositories (lockfiles, build artifacts, binaries) into an LLM inflates token cost and degrades reasoning quality.
2. **Slow Batch Loops:** Agents blindly launch multi-hour sweeps, backtests, or repo-wide analyses without measuring single-unit latency first.
3. **Serial Bottlenecks:** Independent checks, research tasks, and test suites execute one-by-one instead of fanning out in parallel.
4. **Trust-Me Hallucinations:** Agents claim "tests pass and no secrets leaked" without producing an auditable local verification receipt.

`agent-workflow-kit` solves all four with **4 tiny, composable, zero-dependency CLI primitives**.

---

## Quickstart (Zero Installs — Python 3.10+ Stdlib Only)

```bash
# Run the full unit & CLI test suite
python3 -m unittest discover -s tests -v

# 1. Benchmark-First Gate (5-Minute Break-Even Rule)
python3 -m agent_workflow_kit bench-gate \
  --cmd "python3 -m unittest discover -s tests" \
  --slices 500 --parallelism 4 --speedup 5

# 2. Deterministic Token-Budgeted Context Pack (SHA-256 indexed)
python3 -m agent_workflow_kit context-pack --root . --budget 16000 --out /tmp/context.md

# 3. Witness-Verified Post-Agent Receipt (tests + secret/host-path leak scan)
python3 -m agent_workflow_kit verify-gate \
  --target . \
  --test-cmd "python3 -m unittest discover -s tests" \
  --exclude-scan verify_gate.py

# 4. Parallel Fan-Out / Fan-In Workflow DAG Runner
python3 -m agent_workflow_kit run-dag --spec examples/sample_dag.json --workers 4
```

---

## Architecture

```mermaid
flowchart LR
    A[Repository / Brief] --> B[context-pack<br/>Token Budget + SHA-256]
    B --> C[bench-gate<br/>1-Slice Timing + 5-Min Break-Even]
    C -->|PROCEED| D[run-dag<br/>Parallel Fan-Out / Fan-In]
    C -->|OPTIMIZE_FIRST| E[Refactor / Cache / Index] --> C
    D --> F[verify-gate<br/>Tests + Leak Scanner + Receipt]
    F -->|PASS| G[Human Review / Ship]
```

---

## Links

- Website: [https://anitya.fun](https://anitya.fun)
- GitHub: [https://github.com/AnityaLab](https://github.com/AnityaLab)
- Tools Directory: [https://anityalab.github.io/anitya-tools/](https://anityalab.github.io/anitya-tools/)

## License

[MIT](./LICENSE) — Copyright (c) 2026 Zhiyang Guo / [AnityaLab](https://github.com/AnityaLab).
