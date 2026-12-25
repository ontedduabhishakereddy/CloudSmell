"""Measure the analyzer's false-positive rate on a labelled sample corpus.

A sample file marks every real smell on its line with a comment such as
`# smell: CS-001` (Python) or `// smell: CS-001` (TypeScript) (several IDs: `# smell: CS-001, CS-004`). A finding on a
line with that rule ID marked is a true positive; any other finding is a
false positive; a marked smell with no finding is a false negative. Files
without markers (golden solutions, good samples) must produce no findings.

    python -m bench.false_positives [PATH ...] [--max-rate 0.20] [--out FILE]

Default corpus: examples/, tests/fixtures/naive/ and every task's golden/.
Exit code 1 if the false-positive rate is above --max-rate (Phase 0 target 20%).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from cloudsmell_polyglot.engine import iter_source_files, scan

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CORPUS = [ROOT / "examples", ROOT / "tests" / "fixtures" / "naive", *sorted((ROOT / "bench" / "tasks").glob("task*/golden"))]
MARKER = re.compile(r"(?:#|//)\s*smell:\s*((?:CS-\d{3}[,\s]*)+)")


def expected_smells(paths: list[Path]) -> set[tuple[str, int, str]]:
    """(file, line, rule_id) for every `# smell:` marker in the corpus."""
    labels = set()
    for f in iter_source_files([str(p) for p in paths]):
        for n, line in enumerate(f.read_text().splitlines(), 1):
            m = MARKER.search(line)
            if m:
                labels |= {(str(f.resolve()), n, rid) for rid in re.findall(r"CS-\d{3}", m.group(1))}
    return labels


def measure(paths: list[Path]) -> dict:
    expected = expected_smells(paths)
    found = {(str(Path(f.file).resolve()), f.line, f.rule_id) for f in scan([str(p) for p in paths])}
    tp, fp, fn = found & expected, found - expected, expected - found

    def rel(items):
        return sorted(f"{Path(f).relative_to(ROOT) if Path(f).is_relative_to(ROOT) else f}:{n} {r}" for f, n, r in items)

    per_rule = {}
    for rid in sorted({r for *_, r in found | expected}):
        t, p, n = (sum(1 for *_, r in s if r == rid) for s in (tp, fp, fn))
        per_rule[rid] = {"true_positives": t, "false_positives": p, "false_negatives": n}
    return {
        "corpus": [str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p) for p in paths],
        "findings": len(found),
        "true_positives": len(tp),
        "false_positives": len(fp),
        "false_negatives": len(fn),
        # Share of reported findings that are wrong (the Phase 0 metric).
        "false_positive_rate": round(len(fp) / len(found), 4) if found else 0.0,
        "recall": round(len(tp) / len(expected), 4) if expected else 1.0,
        "by_rule": per_rule,
        "false_positive_list": rel(fp),
        "false_negative_list": rel(fn),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("paths", nargs="*", type=Path, help="files or folders (default: built-in corpus)")
    ap.add_argument("--max-rate", type=float, default=0.20, help="fail above this false-positive rate (default 0.20)")
    ap.add_argument("--out", type=Path, help="write the JSON report here instead of stdout")
    args = ap.parse_args(argv)
    report = measure([p.resolve() for p in args.paths] or DEFAULT_CORPUS)
    report["max_rate"] = args.max_rate
    report["pass"] = report["false_positive_rate"] <= args.max_rate
    text = json.dumps(report, indent=2)
    if args.out:
        args.out.write_text(text + "\n")
    else:
        print(text)
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
