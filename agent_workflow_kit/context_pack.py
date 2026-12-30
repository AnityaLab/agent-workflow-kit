"""Deterministic, token-budgeted repository context packer.

Eliminates context rot by producing a reproducible, SHA-256-indexed Markdown
bundle of high-signal source files within a strict token ceiling.
"""

from __future__ import annotations

import fnmatch
import hashlib
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

DEFAULT_IGNORE_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    "target",
    "dist",
    "build",
    "__pycache__",
    ".venv",
    "venv",
    ".next",
    ".nuxt",
    ".pytest_cache",
    ".mypy_cache",
    "coverage",
    "out",
}

DEFAULT_IGNORE_GLOBS = (
    "*.lock",
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "Cargo.lock",
    "*.min.js",
    "*.min.css",
    "*.map",
    "*.png",
    "*.jpg",
    "*.jpeg",
    "*.webp",
    "*.gif",
    "*.pdf",
    "*.zip",
    "*.tar*",
    "*.gz",
    "*.wasm",
    "*.pyc",
    "*.so",
    "*.dylib",
)

PRIORITY_EXTS = {
    ".rs": 1,
    ".sol": 1,
    ".move": 1,
    ".py": 2,
    ".ts": 2,
    ".tsx": 2,
    ".go": 2,
    ".js": 3,
    ".toml": 3,
    ".json": 4,
    ".md": 5,
    ".yml": 5,
    ".yaml": 5,
}


@dataclass(frozen=True)
class PackedFile:
    rel_path: str
    bytes_size: int
    est_tokens: int
    sha256: str


@dataclass(frozen=True)
class ContextPackResult:
    root: str
    token_budget: int
    used_tokens: int
    included_files: list[PackedFile]
    skipped_files: list[str]
    manifest_sha256: str
    bundle_markdown: str


def estimate_tokens(text: str) -> int:
    """Fast conservative token estimate (~3.8 chars/token for code)."""
    return max(1, int(len(text) / 3.8) + 1)


def is_likely_binary(raw: bytes) -> bool:
    if not raw:
        return False
    sample = raw[:4096]
    return b"\x00" in sample


def _matches_any(name: str, rel: str, globs: Iterable[str]) -> bool:
    for g in globs:
        if fnmatch.fnmatch(name, g) or fnmatch.fnmatch(rel, g):
            return True
    return False


def pack_context(
    root_dir: str | Path,
    token_budget: int = 24000,
    max_file_bytes: int = 120_000,
    extra_ignore_globs: Iterable[str] = (),
) -> ContextPackResult:
    """Walk root_dir deterministically and pack source files under token_budget."""
    root = Path(root_dir).resolve()
    ignore_globs = list(DEFAULT_IGNORE_GLOBS) + list(extra_ignore_globs)

    candidates: list[tuple[int, str, Path]] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in DEFAULT_IGNORE_DIRS)
        for fname in sorted(filenames):
            full = Path(dirpath) / fname
            rel = full.relative_to(root).as_posix()
            if _matches_any(fname, rel, ignore_globs):
                continue
            prio = PRIORITY_EXTS.get(full.suffix.lower(), 8)
            candidates.append((prio, rel, full))

    candidates.sort(key=lambda item: (item[0], item[1]))

    included: list[PackedFile] = []
    skipped: list[str] = []
    sections: list[str] = []
    used_tokens = 0
    manifest_hasher = hashlib.sha256()

    for _, rel, full in candidates:
        try:
            raw = full.read_bytes()
        except OSError:
            skipped.append(f"{rel} (unreadable)")
            continue
        if len(raw) > max_file_bytes:
            skipped.append(f"{rel} (exceeds {max_file_bytes} bytes)")
            continue
        if is_likely_binary(raw):
            skipped.append(f"{rel} (binary)")
            continue

        text = raw.decode("utf-8", errors="replace")
        tokens = estimate_tokens(text)
        if used_tokens + tokens > token_budget:
            skipped.append(f"{rel} (over token budget: +{tokens})")
            continue

        digest = hashlib.sha256(raw).hexdigest()
        included.append(PackedFile(rel, len(raw), tokens, digest[:16]))
        manifest_hasher.update(f"{rel}:{digest}\n".encode("utf-8"))
        used_tokens += tokens

        lang = full.suffix.lstrip(".").lower()
        sections.append(f"### `{rel}` ({tokens} est. tokens, sha256:{digest[:12]})\n```{lang}\n{text.rstrip()}\n```\n")

    manifest_sha = manifest_hasher.hexdigest()[:16]
    header = [
        "# Deterministic Context Pack",
        f"- **Manifest SHA-256:** `{manifest_sha}`",
        f"- **Included Files:** `{len(included)}` | **Skipped:** `{len(skipped)}`",
        f"- **Estimated Tokens:** `{used_tokens} / {token_budget}`",
        "",
        "## File Index",
    ]
    for pf in included:
        header.append(f"- `{pf.rel_path}` — {pf.est_tokens} tokens (`{pf.sha256}`)")
    header.append("\n---\n")

    bundle = "\n".join(header) + "\n".join(sections)
    return ContextPackResult(
        root=root.name,
        token_budget=token_budget,
        used_tokens=used_tokens,
        included_files=included,
        skipped_files=skipped,
        manifest_sha256=manifest_sha,
        bundle_markdown=bundle,
    )
