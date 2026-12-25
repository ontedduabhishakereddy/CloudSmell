"""Walks source paths and runs the matching language plugin on each file."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from .catalog import Rule, load_catalog
from .models import Finding
from .plugins import PLUGINS

EXCLUDED_DIRS = {
    ".git", ".hg", ".tox", ".venv", "venv", "env", "__pycache__",
    "node_modules", "build", "dist", "site-packages",
    "target", "obj", ".gradle", ".mvn",  # Java / .NET build output
}


def iter_source_files(paths: list[str]):
    for p in paths:
        path = Path(p)
        if path.is_file():
            if path.suffix in PLUGINS:
                yield path
            continue
        for root, dirs, files in os.walk(path):
            dirs[:] = sorted(d for d in dirs if d not in EXCLUDED_DIRS and not d.endswith(".egg-info"))
            for name in sorted(files):
                f = Path(root, name)
                if f.suffix in PLUGINS:
                    yield f


def _display_path(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(Path.cwd().resolve()))
    except ValueError:
        return str(path)


def scan_texts(files: list[tuple[str, str]], rules: dict[str, Rule] | None = None) -> list[Finding]:
    """Scan in-memory (path, source) pairs, e.g. files fetched from GitHub.
    Files that cannot be parsed are skipped with a warning."""
    rules = rules or load_catalog()
    findings: list[Finding] = []
    for path, source in files:
        analyzer = PLUGINS.get(Path(path).suffix)
        if analyzer is None:
            continue
        try:
            findings += analyzer(source, path, rules)
        except SyntaxError as e:
            print(f"cloudsmell: skipped {path}: {e}", file=sys.stderr)
    return sorted(findings)


def scan(paths: list[str], rules: dict[str, Rule] | None = None) -> list[Finding]:
    """Scan files/directories. Files that cannot be parsed are skipped with a warning."""
    rules = rules or load_catalog()
    findings: list[Finding] = []
    for f in iter_source_files(paths):
        try:
            source = f.read_text(encoding="utf-8")
            findings += PLUGINS[f.suffix](source, _display_path(f), rules)
        except (SyntaxError, UnicodeDecodeError) as e:
            print(f"cloudsmell: skipped {f}: {e}", file=sys.stderr)
    return sorted(findings)
