"""CloudSmellBench runner.

  ccg-bench run --task 001 --solution path/to/code
      Run the task's tests against the solution on a local emulator, count the
      cloud API calls the solution makes, scan it for cloud smells, and write
      a JSON report.

  ccg-bench run --task 001 --model anthropic/claude-opus-5.5
      Same, but first ask the LLM (llm settings in .cloudcostguard.yml) to
      write the solution from the task's prompt.md and starter code.

  ccg-bench oracle --task 001 --before path/to/old --after path/to/new
      Decide whether a change is an accepted fix: tests pass after the change
      AND it makes fewer cloud API calls.

  ccg-bench fix --task 001 --solution path/to/code
      Fix CS-001 findings in the solution's handler.py with the LLM, and keep
      the fix only if the oracle accepts it.

  ccg-bench leaderboard reports/*.json
      Summarise run reports per model: % tasks passing, avg smells, avg API calls.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import yaml

from cloudsmell_polyglot.config import ConfigError, load_config
from cloudsmell_polyglot.engine import scan
from oracle.emulator import Emulator
from oracle.fixer import fix_file
from oracle.harness import run_tests_and_count_calls
from oracle.llm import LLMError, extract_code, make_llm
from oracle.oracle import decide

TASKS_DIR = Path(__file__).resolve().parents[1] / "tasks"
RUNS_DIR = Path(__file__).resolve().parents[1] / "runs"

GENERATE_SYSTEM_PROMPT = """\
You are a software developer. Implement the task below in Python.
Return the complete contents of handler.py in one ```python code block.
"""


def find_task(task_id: str) -> Path:
    path = TASKS_DIR / f"task{task_id.removeprefix('task').zfill(3)}"
    if not (path / "metadata.yaml").exists():
        raise SystemExit(f"ccg-bench: unknown task '{task_id}' (looked in {path})")
    return path


def smell_summary(code_dir: Path) -> dict:
    findings = scan([str(code_dir)])
    return {
        "total": len(findings),
        "by_rule": dict(sorted(Counter(f.rule_id for f in findings).items())),
        "findings": [f.to_dict() for f in findings],
    }


def build_report(task_dir: Path, solution: Path, emulator: Emulator, repeat: int) -> dict:
    meta = yaml.safe_load((task_dir / "metadata.yaml").read_text())
    started = time.monotonic()
    runs = [run_tests_and_count_calls(task_dir, solution, emulator) for _ in range(repeat)]
    first = runs[0]
    report = {
        "task": meta["id"],
        "title": meta["title"],
        "solution": str(solution),
        "emulator": emulator.kind,
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tests": {
            "pass": all(r.tests_pass for r in runs),
            "passed": first.passed,
            "failed": first.failed,
            "errors": first.errors,
        },
        "api_calls": {
            "total": first.call_count,
            "by_operation": first.calls_by_operation,
        },
        "smells": smell_summary(solution),
        "timing": {
            "test_seconds": [r.duration_seconds for r in runs],
            "total_seconds": round(time.monotonic() - started, 2),
        },
    }
    if repeat > 1:
        totals = [r.call_count for r in runs]
        report["api_calls"]["runs"] = totals
        report["api_calls"]["stable"] = all(r.calls_by_operation == first.calls_by_operation for r in runs)
    if not report["tests"]["pass"]:
        report["tests"]["output"] = next(r for r in runs if not r.tests_pass).output
    return report


def _write(report: dict, out: str | None) -> None:
    text = json.dumps(report, indent=2)
    if out:
        Path(out).write_text(text + "\n")
        print(f"report written to {out}", file=sys.stderr)
    else:
        print(text)


def _config(args):
    try:
        return load_config(Path.cwd(), args.config)
    except ConfigError as e:
        raise SystemExit(f"ccg-bench: {e}")


def _emulator(args, task_dir: Path, config) -> Emulator:
    return Emulator(args.emulator or config.emulator, task_dir, args.endpoint or config.endpoint)


def generate_solution(task_dir: Path, llm, out_dir: Path) -> Path:
    """Ask the LLM to write handler.py for a task; returns the solution directory."""
    prompt = (task_dir / "prompt.md").read_text()
    starter = task_dir / "starter" / "handler.py"
    if starter.exists():
        prompt += f"\n\nStarter code (handler.py):\n```python\n{starter.read_text()}```\n"
    code = extract_code(llm(GENERATE_SYSTEM_PROMPT, prompt))
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "handler.py").write_text(code)
    return out_dir


def cmd_run(args) -> int:
    task_dir = find_task(args.task)
    config = _config(args)
    if args.model:
        try:
            llm = make_llm(config.llm, args.model)
            solution = generate_solution(task_dir, llm, Path(args.workdir or RUNS_DIR) / args.model / task_dir.name)
        except LLMError as e:
            raise SystemExit(f"ccg-bench: {e}")
        print(f"generated {solution / 'handler.py'}", file=sys.stderr)
    else:
        solution = Path(args.solution).resolve()
    if not (solution / "handler.py").exists():
        raise SystemExit(f"ccg-bench: {solution} has no handler.py")
    with _emulator(args, task_dir, config) as emu:
        report = build_report(task_dir, solution, emu, args.repeat)
    if args.model:
        report = {"model": args.model, **report}
    _write(report, args.out)
    return 0 if report["tests"]["pass"] else 1


def cmd_oracle(args) -> int:
    task_dir = find_task(args.task)
    before_dir, after_dir = Path(args.before).resolve(), Path(args.after).resolve()
    with _emulator(args, task_dir, _config(args)) as emu:
        before = run_tests_and_count_calls(task_dir, before_dir, emu)
        after = run_tests_and_count_calls(task_dir, after_dir, emu)
    accept, reason = decide(before, after)
    _write({
        "task": task_dir.name.removeprefix("task"),
        "emulator": emu.kind,
        "accept": accept,
        "reason": reason,
        "before": {"code": str(before_dir), **before.to_dict(), "smells": smell_summary(before_dir)["by_rule"]},
        "after": {"code": str(after_dir), **after.to_dict(), "smells": smell_summary(after_dir)["by_rule"]},
    }, args.out)
    return 0 if accept else 1


def cmd_fix(args, llm=None) -> int:
    task_dir = find_task(args.task)
    config = _config(args)
    file_path = Path(args.solution).resolve() / "handler.py"
    if not file_path.exists():
        raise SystemExit(f"ccg-bench: {file_path} not found")
    try:
        llm = llm or make_llm(config.llm, args.model)
    except LLMError as e:
        raise SystemExit(f"ccg-bench: {e}")
    findings = scan([str(file_path)])
    with _emulator(args, task_dir, config) as emu:
        result = fix_file(file_path, findings, task_dir, emu, llm, args.max_attempts or config.llm.max_attempts)
    report = {"task": task_dir.name.removeprefix("task"), **result.to_dict()}
    if result.accepted and args.apply:
        file_path.write_text(result.fixed_source)
        report["applied"] = True
    _write(report, args.out)
    if result.diff and not args.out:
        print(result.diff, file=sys.stderr)
    return 0 if result.accepted else 1


def leaderboard(reports: list[dict]) -> dict:
    by_model: dict[str, list[dict]] = {}
    for r in reports:
        by_model.setdefault(r.get("model") or r["solution"], []).append(r)
    rows = []
    for model, rs in by_model.items():
        n = len(rs)
        rows.append({
            "model": model,
            "tasks": n,
            "tests_pass_pct": round(100 * sum(r["tests"]["pass"] for r in rs) / n, 1),
            "avg_smells": round(sum(r["smells"]["total"] for r in rs) / n, 2),
            "avg_api_calls": round(sum(r["api_calls"]["total"] for r in rs) / n, 2),
            "per_task": {r["task"]: {"pass": r["tests"]["pass"], "smells": r["smells"]["total"],
                                     "api_calls": r["api_calls"]["total"]} for r in rs},
        })
    rows.sort(key=lambda row: (-row["tests_pass_pct"], row["avg_smells"], row["avg_api_calls"]))
    return {"generated": datetime.now(timezone.utc).isoformat(timespec="seconds"), "models": rows}


def cmd_leaderboard(args) -> int:
    reports = [json.loads(Path(p).read_text()) for p in args.reports]
    _write(leaderboard(reports), args.out)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ccg-bench", description="CloudSmellBench runner")
    sub = parser.add_subparsers(dest="command", required=True)

    def emulator_args(p):
        p.add_argument("--task", required=True, help="task ID, e.g. 001")
        p.add_argument("--emulator", choices=["auto", "localstack", "moto"], default=None,
                       help="auto = localstack if Docker is running and LOCALSTACK_AUTH_TOKEN is set, else moto "
                            "(default: emulator.command in .cloudcostguard.yml, else auto)")
        p.add_argument("--endpoint", help="use an emulator already running at this URL")
        p.add_argument("--out", help="write the JSON report to this file instead of stdout")
        p.add_argument("--config", help="config file (default: nearest .cloudcostguard.yml)")

    p_run = sub.add_parser("run", help="run a task against a solution (or a model) and write a report")
    emulator_args(p_run)
    source = p_run.add_mutually_exclusive_group(required=True)
    source.add_argument("--solution", help="directory containing the solution's handler.py")
    source.add_argument("--model", help="generate the solution with this LLM model first")
    p_run.add_argument("--workdir", help=f"where generated solutions are saved (default: {RUNS_DIR})")
    p_run.add_argument("--repeat", type=int, default=1, help="run N times and check the call count is stable")
    p_run.set_defaults(func=cmd_run)

    p_oracle = sub.add_parser("oracle", help="accept or reject a change (tests pass AND fewer API calls)")
    emulator_args(p_oracle)
    p_oracle.add_argument("--before", required=True, help="directory with the original handler.py")
    p_oracle.add_argument("--after", required=True, help="directory with the changed handler.py")
    p_oracle.set_defaults(func=cmd_oracle)

    p_fix = sub.add_parser("fix", help="fix CS-001 in a solution with the LLM, verified by the oracle")
    emulator_args(p_fix)
    p_fix.add_argument("--solution", required=True, help="directory containing the handler.py to fix")
    p_fix.add_argument("--model", help="override llm.model from the config")
    p_fix.add_argument("--max-attempts", type=int, help="LLM attempts before giving up (default: llm.max_attempts, 3)")
    p_fix.add_argument("--apply", action="store_true", help="overwrite handler.py when the fix is accepted")
    p_fix.set_defaults(func=cmd_fix)

    p_lb = sub.add_parser("leaderboard", help="summarise run reports per model")
    p_lb.add_argument("reports", nargs="+", help="JSON reports from ccg-bench run")
    p_lb.add_argument("--out", help="write the leaderboard to this file instead of stdout")
    p_lb.set_defaults(func=cmd_leaderboard)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
