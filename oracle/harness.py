"""Run a task's tests against code under test and count its cloud API calls."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .emulator import Emulator


@dataclass
class RunResult:
    tests_pass: bool
    passed: int
    failed: int
    errors: int
    call_count: int
    calls_by_operation: dict[str, int] = field(default_factory=dict)
    duration_seconds: float = 0.0
    output: str = ""  # pytest output, kept for failure reasons

    def to_dict(self, include_output: bool = False) -> dict:
        d = asdict(self)
        if not include_output:
            d.pop("output")
        return d


def run_tests_and_count_calls(task_dir: Path, code_dir: Path, emulator: Emulator) -> RunResult:
    """Run task_dir/tests against code_dir on a started emulator."""
    task_dir, code_dir = Path(task_dir).resolve(), Path(code_dir).resolve()
    with tempfile.TemporaryDirectory() as tmp:
        result_path = Path(tmp, "result.json")
        env = {
            **os.environ,
            **emulator.env(),
            "CCG_SOLUTION_DIR": str(code_dir),
            "CCG_RESULT_PATH": str(result_path),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        cmd = [
            sys.executable, "-m", "pytest", str(task_dir / "tests"),
            "-p", "oracle.callcount", "-q", "--no-header", "-p", "no:cacheprovider",
            "--rootdir", str(task_dir),
        ]
        start = time.monotonic()
        proc = subprocess.run(cmd, env=env, capture_output=True, text=True)
        duration = time.monotonic() - start
        if not result_path.exists():
            raise RuntimeError(f"test run did not produce a result:\n{proc.stdout}\n{proc.stderr}")
        data = json.loads(result_path.read_text())

    outcomes = data["outcomes"]
    passed, failed, errors = outcomes.get("passed", 0), outcomes.get("failed", 0), outcomes.get("error", 0)
    return RunResult(
        tests_pass=data["exit_status"] == 0 and passed > 0 and failed == 0 and errors == 0,
        passed=passed,
        failed=failed,
        errors=errors,
        call_count=sum(data["calls"].values()),
        calls_by_operation=data["calls"],
        duration_seconds=round(duration, 2),
        output=proc.stdout[-4000:],
    )
