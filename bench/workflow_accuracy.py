"""Measure the GitHub Actions guardrail check on a labelled set of workflows.

Each workflow in bench/workflow_corpus/ marks every real problem on its line with
`# smell: GHA-001` (several: `# smell: GHA-001, GHA-005`). A finding on a line
marked with its rule is correct; any other finding is a false alarm; a marked
problem with no finding is a miss. Workflows without markers must be clean.
Two repository cases cover GHA-017 and GHA-018 (they are about the whole repo).

    python -m bench.workflow_accuracy [--out FILE]

Precision = correct findings / all findings; recall = marked problems found /
marked problems. The set was written for the rules (with tricky clean cases), so
it checks the rules do what they say; it is not a real-world precision.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from cloudsmell_polyglot.workflow_audit import audit_repository, audit_workflow

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "bench" / "workflow_corpus"
MARKER = re.compile(r"#\s*smell:\s*((?:GHA-\d{3}[,\s]*)+)")

_WF = "on: [push]\npermissions:\n  contents: read\njobs:\n  b:\n    runs-on: ubuntu-latest\n    timeout-minutes: 5\n    steps:\n      - run: echo ok\n"
# (name, files, expected repository-rule ids)
REPO_CASES = [
    ("repo-without-dependabot-or-codeowners", {".github/workflows/ci.yml": _WF}, {"GHA-017", "GHA-018"}),
    ("repo-with-dependabot-and-codeowners", {
        ".github/workflows/ci.yml": _WF,
        ".github/dependabot.yml": "version: 2\nupdates:\n  - package-ecosystem: github-actions\n    directory: /\n",
        ".github/CODEOWNERS": "/.github/workflows/ @org/security\n"}, set()),
]


def measure(corpus: Path = CORPUS) -> dict:
    expected: set[tuple[str, int, str]] = set()
    found: set[tuple[str, int, str]] = set()
    files = sorted(corpus.glob("*.yml"))
    for f in files:
        text = f.read_text(encoding="utf-8")
        for n, line in enumerate(text.splitlines(), 1):
            m = MARKER.search(line)
            if m:
                expected |= {(f.name, n, r) for r in re.findall(r"GHA-\d{3}", m.group(1))}
        found |= {(f.name, i.line or 0, i.rule_id) for i in audit_workflow(text)}
    for name, repo_files, rules in REPO_CASES:
        expected |= {(name, 0, r) for r in rules}
        found |= {(name, 0, i["rule_id"]) for i in audit_repository(repo_files).repository}

    tp, fp, fn = found & expected, found - expected, expected - found
    by_rule = {}
    for rid in sorted({r for *_, r in found | expected}):
        t, p, n = (sum(1 for *_, r in s if r == rid) for s in (tp, fp, fn))
        by_rule[rid] = {"true_positives": t, "false_positives": p, "false_negatives": n}
    fmt = lambda s: sorted(f"{f}:{n} {r}" for f, n, r in s)  # noqa: E731
    return {
        "corpus": str(corpus.relative_to(ROOT)),
        "workflows": len(files) + len(REPO_CASES),
        "findings": len(found),
        "true_positives": len(tp),
        "false_positives": len(fp),
        "false_negatives": len(fn),
        "precision": round(len(tp) / len(found), 4) if found else 1.0,
        "recall": round(len(tp) / len(expected), 4) if expected else 1.0,
        "by_rule": by_rule,
        "false_positive_list": fmt(fp),
        "false_negative_list": fmt(fn),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)
    report = measure()
    text = json.dumps(report, indent=2)
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if not report["false_positives"] and not report["false_negatives"] else 1


if __name__ == "__main__":
    sys.exit(main())
