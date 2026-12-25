import importlib.util
import json
import os
import sys
import uuid
from pathlib import Path

import boto3
import pytest

ROLE = "arn:aws:iam::123456789012:role/step-functions"
DEFINITION = json.dumps({"StartAt": "Done", "States": {"Done": {"Type": "Pass", "End": True}}})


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
def sfn():
    return boto3.client("stepfunctions")


@pytest.fixture
def machine(sfn):
    arn = sfn.create_state_machine(name="orders-" + uuid.uuid4().hex[:8], definition=DEFINITION, roleArn=ROLE)["stateMachineArn"]
    yield arn
    sfn.delete_state_machine(stateMachineArn=arn)


def start(sfn, machine, names):
    for n in names:
        sfn.start_execution(stateMachineArn=machine, name=n)
