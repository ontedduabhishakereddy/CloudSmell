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
def make_secrets():
    """Returns a function that creates secrets with the given names under a fresh
    top-level prefix and returns that prefix. They are deleted after the test."""
    client = boto3.client("secretsmanager")
    created = []

    def make(names):
        root = "t-" + uuid.uuid4().hex[:8] + "/"
        for n in names:
            client.create_secret(Name=root + n, SecretString="value")
            created.append(root + n)
        return root

    yield make
    for name in created:
        client.delete_secret(SecretId=name, ForceDeleteWithoutRecovery=True)
