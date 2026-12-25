import importlib.util
import os
import sys
import time
import uuid
from pathlib import Path

import boto3
import botocore.client
import botocore.exceptions
import pytest

_logs = boto3.client("logs")
_group = "audit-" + uuid.uuid4().hex[:8]
_logs.create_log_group(logGroupName=_group)
os.environ["AUDIT_LOG_GROUP"] = _group

MAX_EVENTS = 10_000


@pytest.fixture(scope="session", autouse=True)
def put_log_events_rules():
    """Make PutLogEvents reject a batch that is not in chronological order or
    has more than 10,000 events, as CloudWatch Logs does. Emulators (moto)
    accept both, which would let such a solution pass here and fail on AWS."""
    inner = botocore.client.BaseClient._make_api_call

    def make_api_call(self, operation_name, api_params):
        if operation_name == "PutLogEvents":
            stamps = [e["timestamp"] for e in api_params.get("logEvents", [])]
            if stamps != sorted(stamps) or len(stamps) > MAX_EVENTS:
                raise botocore.exceptions.ClientError(
                    {"Error": {"Code": "InvalidParameterException",
                               "Message": "Log events in a single PutLogEvents request must be in chronological order "
                                          f"and at most {MAX_EVENTS}"}},
                    operation_name,
                )
        return inner(self, operation_name, api_params)

    botocore.client.BaseClient._make_api_call = make_api_call
    yield
    botocore.client.BaseClient._make_api_call = inner


@pytest.fixture(scope="session")
def solution():
    """The code under test: CCG_SOLUTION_DIR/handler.py."""
    path = Path(os.environ["CCG_SOLUTION_DIR"], "handler.py")
    spec = importlib.util.spec_from_file_location("solution_handler", path)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(path.parent))
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def stream():
    return "deploys-" + uuid.uuid4().hex[:8]


def make_events(n, start_ms=None):
    """n events from the last few minutes, in shuffled (deterministic) order."""
    base = start_ms or int(time.time() * 1000) - 600_000
    events = [{"timestamp": base + i * 100, "message": f"event {i:04d}"} for i in range(n)]
    return events[::2] + events[1::2]


def read_stream(stream):
    """(timestamp, message) of every event in the stream, oldest first."""
    out, kwargs = [], {"logGroupName": _group, "logStreamName": stream, "startFromHead": True}
    while True:
        resp = _logs.get_log_events(**kwargs)
        out += [(e["timestamp"], e["message"]) for e in resp["events"]]
        if not resp["events"] or resp["nextForwardToken"] == kwargs.get("nextToken"):
            return out
        kwargs["nextToken"] = resp["nextForwardToken"]


def stream_exists(stream):
    return any(s["logStreamName"] == stream for s in
               _logs.describe_log_streams(logGroupName=_group, logStreamNamePrefix=stream)["logStreams"])


def create_stream(stream):
    _logs.create_log_stream(logGroupName=_group, logStreamName=stream)
