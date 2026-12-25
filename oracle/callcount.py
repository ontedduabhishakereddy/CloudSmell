"""pytest plugin that counts cloud API calls made by the code under test.

Loaded with `pytest -p oracle.callcount`. It wraps botocore's
BaseClient._make_api_call (the single point every boto3 client and resource
API call goes through) and counts a call only when the code under test is on
the call stack. Calls the tests make themselves (seeding data, checking
results) are not counted. Retries happen below this point, so each logical
API call counts once and the number is stable across runs.

Environment:
  CCG_SOLUTION_DIR  directory of the code under test (required)
  CCG_RESULT_PATH   where to write the JSON result (required)
  CCG_SKIP_TESTS    "1": frames in test files do not count as code under test
                    (used when the tests live inside the repository, so calls a
                    test makes itself to seed or check data are not counted)
"""

from __future__ import annotations

import json
import os
import sys
from collections import Counter
from pathlib import Path

import botocore.client

_solution_dir = os.path.realpath(os.environ.get("CCG_SOLUTION_DIR", "")) + os.sep
_calls: Counter = Counter()
_outcomes: Counter = Counter()
_original = botocore.client.BaseClient._make_api_call


_skip_tests = os.environ.get("CCG_SKIP_TESTS") == "1"


def _is_test_file(path: str) -> bool:
    rel = path[len(_solution_dir):].replace(os.sep, "/").lower()
    name = rel.rsplit("/", 1)[-1]
    return (name.startswith("test_") or name.endswith("_test.py") or name == "conftest.py"
            or any(p in ("test", "tests") for p in rel.split("/")[:-1]))


def _called_from_solution() -> bool:
    frame = sys._getframe(2)
    while frame is not None:
        name = frame.f_code.co_filename
        if name.startswith("<"):  # "<frozen runpy>", "<string>": not a file (realpath would put it in the cwd)
            frame = frame.f_back
            continue
        path = os.path.realpath(name)
        if path.startswith(_solution_dir) and not (_skip_tests and _is_test_file(path)):
            return True
        frame = frame.f_back
    return False


def _counting_make_api_call(self, operation_name, api_params):
    if _called_from_solution():
        _calls[f"{self.meta.service_model.service_name}.{operation_name}"] += 1
    return _original(self, operation_name, api_params)


def pytest_configure(config):
    botocore.client.BaseClient._make_api_call = _counting_make_api_call


def pytest_unconfigure(config):
    botocore.client.BaseClient._make_api_call = _original


def pytest_runtest_logreport(report):
    if report.when == "call":
        _outcomes[report.outcome] += 1
    elif report.outcome == "failed":  # setup/teardown error
        _outcomes["error"] += 1
    elif report.outcome == "skipped":
        _outcomes["skipped"] += 1


def pytest_sessionfinish(session, exitstatus):
    path = os.environ.get("CCG_RESULT_PATH")
    if not path:
        return
    Path(path).write_text(json.dumps({
        "exit_status": int(exitstatus),
        "outcomes": dict(_outcomes),
        "calls": dict(sorted(_calls.items())),
    }))
