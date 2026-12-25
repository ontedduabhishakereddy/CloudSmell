"""Summarise benchmark runner reports for CI.

    python -m bench.ci_summary REPORT.json [...] [--expect N] [--markdown FILE]

Each report comes from `ccg-bench run --task N --solution bench/tasks/taskN/golden
--repeat R`. A task passes when its golden solution passes the tests, the API
call count is the same on every run, and the analyzer finds no smells in it.
Prints a Markdown table (also appended to --markdown, e.g. $GITHUB_STEP_SUMMARY)
and exits 1 if any task fails or fewer than --expect reports exist.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def check(report: dict) -> list[str]:
    """Reasons the report fails; empty if it passes."""
    problems = []
    if not report["tests"]["pass"]:
        t = report["tests"]
        problems.append(f"tests failed ({t['failed']} failed, {t['errors']} errors)")
    if report["api_calls"].get("stable") is False:
        problems.append(f"call count not stable: {report['api_calls']['runs']}")
    if report["smells"]["total"]:
        problems.append(f"{report['smells']['total']} smells: {report['smells']['by_rule']}")
    return problems


def summarize(reports: list[dict]) -> tuple[str, bool]:
    rows = [
        "| Task | Title | Tests | API calls | Stable | Smells | Result |",
        "|------|-------|-------|----------:|--------|-------:|--------|",
    ]
    ok = True
    for r in sorted(reports, key=lambda r: r["task"]):
        problems = check(r)
        ok &= not problems
        calls = r["api_calls"]
        rows.append(
            f"| {r['task']} | {r['title']} | {r['tests']['passed']} passed, {r['tests']['failed']} failed "
            f"| {calls['total']} | {'yes' if calls.get('stable', True) else 'no'} | {r['smells']['total']} "
            f"| {'pass' if not problems else 'FAIL: ' + '; '.join(problems)} |"
        )
    passed = sum(1 for r in reports if not check(r))
    header = f"### CloudSmellBench: {passed}/{len(reports)} tasks pass (golden solutions, emulator: {reports[0]['emulator'] if reports else '-'})\n"
    return header + "\n" + "\n".join(rows) + "\n", ok and bool(reports)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("reports", nargs="+", type=Path)
    ap.add_argument("--markdown", type=Path, help="append the Markdown summary to this file")
    ap.add_argument("--expect", type=int, help="number of tasks that must have a report")
    args = ap.parse_args(argv)
    reports = [json.loads(p.read_text()) for p in args.reports if p.is_file()]
    text, ok = summarize(reports)
    if args.expect is not None and len(reports) < args.expect:
        text += f"\n**{args.expect - len(reports)} of {args.expect} tasks produced no report** (the runner failed before writing it; see the job log).\n"
        ok = False
    print(text)
    if args.markdown:
        with args.markdown.open("a") as f:
            f.write(text)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
