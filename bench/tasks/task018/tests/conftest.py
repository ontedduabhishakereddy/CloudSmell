import importlib.util
import os
import sys
import uuid
from pathlib import Path

import boto3
import pytest


@pytest.fixture(scope="session")
def solution():
    """The code under test: CCG_SOLUTION_DIR/handler.py."""
    path = Path(os.environ["CCG_SOLUTION_DIR"], "handler.py")
    spec = importlib.util.spec_from_file_location("solution_handler", path)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(path.parent))
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def logs():
    return boto3.client("logs")


@pytest.fixture
def group(logs):
    name = "/app/web-" + uuid.uuid4().hex[:8]
    logs.create_log_group(logGroupName=name)
    yield name
    logs.delete_log_group(logGroupName=name)


def create_streams(logs, group, names):
    for n in names:
        logs.create_log_stream(logGroupName=group, logStreamName=n)
