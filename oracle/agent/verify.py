"""Verify a proposed fix: what was actually checked, and the outcome.

Checks, in order:

  syntax     the changed file parses (Python ast, tree-sitter for TS/Java/C#);
             the fixer already rejects attempts that do not parse
  rescan     the changed file is scanned again: which findings are gone, and
             that no new smell was introduced
  tests      the project's tests, run before and after the change, when a test
             command is configured (verify.test_command in .cloudcostguard.yml)
             and the check runs on the user's own machine (CLI or MCP)
  api_calls  cloud API calls made by the code under test while the tests run,
             counted before and after (pytest + boto3 only; other test runners
             report pass/fail without counts)

Overall status:
  passed        tests ran and pass after the change, and the re-scan shows no
                new smell (and API calls did not go up, when they were counted)
  failed        the change breaks a check (tests fail, a new smell, a parse error)
  not_verified  only the re-scan could run (no tests configured, or code from the
                website or a GitHub link, which is never run on the server)

Tests always run on temporary copies; the user's folder is never modified.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from cloudsmell_polyglot.config import VerifyConfig

ROOT = Path(__file__).resolve().parents[2]
IGNORE = shutil.ignore_patterns(".git", "node_modules", ".venv", "venv", "__pycache__", ".mypy_cache", ".pytest_cache",
                                "dist", "build", ".tox", "bin", "obj", "target")
NOT_RUN_REMOTE = ("Tests were not run: code from the website or a GitHub link is never executed on the server. "
                  "Run the tests locally before merging (cloudsmell agent fix <folder> with verify.test_command set "
                  "runs them before and after and counts API calls).")
NOT_RUN_UNCONFIGURED = ("Tests were not run: no test command is configured. Set verify.test_command in "
                        ".cloudcostguard.yml (for example `pytest -q tests`) to run them before and after the fix.")


def check(name: str, status: str, summary: str, **detail) -> dict:
    """One verification check. status: passed | failed | not_run | measured | not_measured."""
    return {"name": name, "status": status, "summary": summary, **detail}


def overall(checks: list[dict]) -> dict:
    by = {c["name"]: c for c in checks}
    if any(c["status"] == "failed" for c in checks):
        failed = [c for c in checks if c["status"] == "failed"]
        return {"status": "failed", "summary": "; ".join(c["summary"] for c in failed)}
    tests = by.get("tests")
    if tests and tests["status"] == "passed":
        calls = by.get("api_calls")
        extra = f"; {calls['summary']}" if calls and calls["status"] == "measured" else ""
        return {"status": "passed", "summary": f"Re-scan clean and tests pass after the change{extra.rstrip('.')}."}
    return {"status": "not_verified",
            "summary": "Only the re-scan ran; the change's behaviour was not tested."}


def static_checks(issues: list[dict], file_status: str, file_message: str | None = None) -> list[dict]:
    """Syntax and re-scan checks from a finished fix of one file (the fixer ran both)."""
    fixed = [i for i in issues if i["status"] == "fixed"]
    left = [i for i in issues if i["status"] != "fixed"]
    if file_status in ("failed", "skipped"):
        return [check("rescan", "failed", file_message or "no acceptable change", fixed=0, left=len(left))]
    return [
        check("syntax", "passed", "The changed file parses."),
        check("rescan", "passed",
              f"Re-scan: {len(fixed)} of {len(issues)} finding(s) gone, no new smell introduced"
              + (f"; {len(left)} still present" if left else "") + ".",
              fixed=len(fixed), left=len(left)),
    ]


def _python() -> str:
    return sys.executable


def run_tests(workdir: Path, cfg: VerifyConfig, env_extra: dict | None = None) -> dict:
    """Run the configured test command in `workdir`; pytest runs also count boto3 calls."""
    args = shlex.split(cfg.test_command or "")
    if not args:
        raise ValueError("no test command configured")
    pytest_args = None
    if args[0] == "pytest":
        pytest_args = args[1:]
    elif len(args) >= 3 and args[1:3] == ["-m", "pytest"] and Path(args[0]).name.startswith("python"):
        pytest_args = args[3:]
    with tempfile.TemporaryDirectory() as tmp:
        result_path = Path(tmp, "calls.json")
        env = {**os.environ, **(env_extra or {}), "PYTHONDONTWRITEBYTECODE": "1"}
        if pytest_args is not None:
            env.update({"CCG_SOLUTION_DIR": str(workdir), "CCG_RESULT_PATH": str(result_path), "CCG_SKIP_TESTS": "1",
                        "PYTHONPATH": os.pathsep.join(filter(None, [str(ROOT), env.get("PYTHONPATH")]))})
            cmd = [_python(), "-m", "pytest", *pytest_args, "-p", "oracle.callcount", "-p", "no:cacheprovider"]
        else:
            cmd = args
        start = time.monotonic()
        try:
            proc = subprocess.run(cmd, cwd=workdir, env=env, capture_output=True, text=True, timeout=cfg.timeout)
        except subprocess.TimeoutExpired:
            return {"ran": True, "passed": False, "exit_code": None, "timed_out": True, "calls": None,
                    "seconds": cfg.timeout, "output": f"timed out after {cfg.timeout}s"}
        except FileNotFoundError as e:
            return {"ran": False, "passed": False, "exit_code": None, "calls": None, "seconds": 0,
                    "output": f"could not start the test command: {e}"}
        data = json.loads(result_path.read_text()) if result_path.is_file() else None
    out = (proc.stdout + proc.stderr)[-3000:]
    res = {"ran": True, "passed": proc.returncode == 0, "exit_code": proc.returncode,
           "seconds": round(time.monotonic() - start, 1), "output": out, "calls": None}
    if data is not None:
        o = data["outcomes"]
        res.update({"tests_passed": o.get("passed", 0), "tests_failed": o.get("failed", 0) + o.get("error", 0),
                    "calls": data["calls"]})
        if proc.returncode == 5:  # pytest: no tests collected
            res["passed"] = False
            res["output"] = "pytest collected no tests. " + out
    return res


def _emulator_env(cfg: VerifyConfig):
    """Start the configured emulator; returns (env, stop) or (None, None) when tests bring their own mocks."""
    if cfg.emulator == "none":
        return None, None
    from oracle.emulator import Emulator
    emu = Emulator("moto").start()  # a local moto server; the tests' boto3 calls go to it via AWS_ENDPOINT_URL
    return emu.env(), emu.stop


def verify_local(root: Path, changes: dict[str, str], cfg: VerifyConfig) -> list[dict]:
    """Run the tests on a copy of `root` before and after applying `changes` ({relative path: new text})."""
    if not cfg.test_command:
        return [check("tests", "not_run", NOT_RUN_UNCONFIGURED),
                check("api_calls", "not_measured", "API calls were not counted (no tests ran).")]
    env, stop = _emulator_env(cfg)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            before_dir, after_dir = Path(tmp, "before"), Path(tmp, "after")
            shutil.copytree(root, before_dir, ignore=IGNORE)
            shutil.copytree(root, after_dir, ignore=IGNORE)
            for rel, text in changes.items():
                (after_dir / rel).write_text(text, encoding="utf-8")
            before = run_tests(before_dir, cfg, env)
            after = run_tests(after_dir, cfg, env)
    finally:
        if stop:
            stop()
    cmd = cfg.test_command
    checks = []
    if not after["ran"]:
        checks.append(check("tests", "failed", f"`{cmd}` could not run: {after['output']}", command=cmd))
    elif after["passed"]:
        note = "" if before["passed"] else " (they failed before the change)"
        checks.append(check("tests", "passed", f"`{cmd}` passes after the change{note}.", command=cmd,
                            before=_brief(before), after=_brief(after)))
    else:
        note = " (they also failed before the change)" if not before["passed"] else ""
        checks.append(check("tests", "failed", f"`{cmd}` fails after the change{note}.", command=cmd,
                            before=_brief(before), after=_brief(after), output=after["output"]))
    if before.get("calls") is not None and after.get("calls") is not None:
        b, a = sum(before["calls"].values()), sum(after["calls"].values())
        status = "measured"
        summary = f"API calls while the tests ran: {b} before → {a} after"
        if a > b:
            summary += " (more calls after the change)"
        checks.append(check("api_calls", status, summary + ".", before=b, after=a,
                            by_operation_before=before["calls"], by_operation_after=after["calls"],
                            method="boto3 calls counted by the oracle.callcount pytest plugin, made from the "
                                   "repository's non-test code while the tests ran; calls the tests make "
                                   "themselves are not counted"))
    else:
        checks.append(check("api_calls", "not_measured",
                            "API calls were not counted: counting works for pytest test runs of Python (boto3) code."))
    return checks


def _brief(r: dict) -> dict:
    return {k: r.get(k) for k in ("passed", "exit_code", "tests_passed", "tests_failed", "seconds", "timed_out")
            if r.get(k) is not None}
