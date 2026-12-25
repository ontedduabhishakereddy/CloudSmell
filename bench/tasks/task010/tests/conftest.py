import importlib.util
import os
import sys
import uuid
from pathlib import Path

import boto3
import botocore.client
import botocore.exceptions
import pytest

BATCH_GET_LIMIT = 20


@pytest.fixture(scope="session", autouse=True)
def batch_get_limit():
    """Make BatchGetSecretValue reject more than 20 IDs, as AWS does. Emulators
    (moto) accept any number, which would let a solution that ignores the
    limit pass here and fail on AWS."""
    inner = botocore.client.BaseClient._make_api_call

    def make_api_call(self, operation_name, api_params):
        if operation_name == "BatchGetSecretValue":
            n = len(api_params.get("SecretIdList", []))
            if n > BATCH_GET_LIMIT:
                raise botocore.exceptions.ClientError(
                    {"Error": {"Code": "ValidationException",
                               "Message": f"SecretIdList accepts at most {BATCH_GET_LIMIT} IDs, got {n}"}},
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
def make_secrets():
    """Returns a function that creates secrets {id: value} under a fresh prefix
    and returns the prefix. Everything created is deleted after the test."""
    client = boto3.client("secretsmanager")
    created = []

    def make(values: dict) -> dict:
        prefix = "t-" + uuid.uuid4().hex[:8] + "/"
        named = {prefix + k: v for k, v in values.items()}
        for name, value in named.items():
            client.create_secret(Name=name, SecretString=value)
            created.append(name)
        return named

    yield make
    for name in created:
        client.delete_secret(SecretId=name, ForceDeleteWithoutRecovery=True)
