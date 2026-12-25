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
def ssm():
    return boto3.client("ssm")


@pytest.fixture
def root(ssm):
    """A fresh top-level path for this test; its parameters are deleted afterwards."""
    root = "/t-" + uuid.uuid4().hex[:8]
    yield root
    names = []
    for page in ssm.get_paginator("get_parameters_by_path").paginate(Path=root, Recursive=True):
        names += [p["Name"] for p in page["Parameters"]]
    for start in range(0, len(names), 10):
        ssm.delete_parameters(Names=names[start:start + 10])


def put_params(ssm, params: dict, secure: set = frozenset()):
    for name, value in params.items():
        ssm.put_parameter(Name=name, Value=value, Type="SecureString" if name in secure else "String")
