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


@pytest.fixture
def make_flags():
    """Returns a function that creates parameters {short name: value} under a fresh
    path and returns {full name: value}. They are deleted after the test."""
    ssm = boto3.client("ssm")
    created = []

    def make(values):
        root = "/t-" + uuid.uuid4().hex[:8] + "/flags/"
        named = {root + k: v for k, v in values.items()}
        for name, value in named.items():
            ssm.put_parameter(Name=name, Value=value, Type="String")
            created.append(name)
        return named

    yield make
    for start in range(0, len(created), 10):
        ssm.delete_parameters(Names=created[start:start + 10])
