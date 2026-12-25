"""Scan the staged (index) version of files, for the pre-commit hook."""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from .engine import scan
from .models import Finding
from .plugins import PLUGINS


def _git(*args: str, cwd: Path | None = None) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


def repo_root(cwd: Path | None = None) -> Path:
    return Path(_git("rev-parse", "--show-toplevel", cwd=cwd).strip())


def staged_files(root: Path) -> list[str]:
    out = _git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z", cwd=root)
    return [p for p in out.split("\0") if p and Path(p).suffix in PLUGINS]


def scan_staged(root: Path) -> list[Finding]:
    """Findings in the staged content of added/changed files, with repo-relative paths.

    Files are read from the index, not the working tree, so unstaged edits
    neither hide nor add findings.
    """
    files = staged_files(root)
    if not files:
        return []
    with tempfile.TemporaryDirectory() as tmp:
        for rel in files:
            blob = subprocess.run(["git", "show", f":{rel}"], cwd=root, check=True, capture_output=True).stdout
            dest = Path(tmp, rel)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(blob)
        findings = scan([str(Path(tmp, rel)) for rel in files])
        tmp_resolved = Path(tmp).resolve()
        out = []
        for f in findings:
            rel = Path(f.file).resolve().relative_to(tmp_resolved).as_posix()
            out.append(Finding(str(root / rel), f.line, f.rule_id, f.message, f.severity))
        return out
