"""The oracle: accept a fix only with evidence that it improved efficiency.

    accept_fix = after.tests_pass AND after.call_count < before.call_count
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .emulator import Emulator
from .harness import RunResult, run_tests_and_count_calls


@dataclass
class OracleVerdict:
    accept: bool
    reason: str
    before: RunResult
    after: RunResult

    def to_dict(self) -> dict:
        return {
            "accept": self.accept,
            "reason": self.reason,
            "before": self.before.to_dict(),
            "after": self.after.to_dict(),
        }


def decide(before: RunResult, after: RunResult) -> tuple[bool, str]:
    if not after.tests_pass:
        return False, f"tests fail after the change ({after.failed} failed, {after.errors} errors)"
    if after.call_count >= before.call_count:
        return False, f"API calls did not decrease ({before.call_count} before, {after.call_count} after)"
    return True, f"tests pass and API calls dropped from {before.call_count} to {after.call_count}"


def evaluate(task_dir: Path, code_before: Path, code_after: Path, emulator: Emulator) -> OracleVerdict:
    before = run_tests_and_count_calls(task_dir, code_before, emulator)
    after = run_tests_and_count_calls(task_dir, code_after, emulator)
    accept, reason = decide(before, after)
    return OracleVerdict(accept, reason, before, after)
