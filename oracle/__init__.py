"""Emulator oracle: run task tests against a local cloud emulator, count the
cloud API calls the code under test makes, and decide whether a fix is
accepted (tests pass AND fewer API calls)."""

from .harness import RunResult, run_tests_and_count_calls
from .oracle import OracleVerdict, evaluate

__all__ = ["OracleVerdict", "RunResult", "evaluate", "run_tests_and_count_calls"]
