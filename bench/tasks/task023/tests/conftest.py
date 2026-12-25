import importlib.util
import os
import sys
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
def ec2():
    return boto3.client("ec2")


@pytest.fixture
def fleet(ec2):
    """Returns a function that launches n instances, stops the first `stopped`
    of them, and returns {instance_id: state}. Instances are terminated after the test."""
    launched = []

    def launch(n, stopped=0):
        image = ec2.describe_images(Owners=["amazon"])["Images"][0]["ImageId"]
        ids = [i["InstanceId"] for i in ec2.run_instances(ImageId=image, MinCount=n, MaxCount=n, InstanceType="t3.micro")["Instances"]]
        launched.extend(ids)
        if stopped:
            ec2.stop_instances(InstanceIds=ids[:stopped])
        return {i: ("stopped" if k < stopped else "running") for k, i in enumerate(ids)}

    yield launch
    if launched:
        ec2.terminate_instances(InstanceIds=launched)
