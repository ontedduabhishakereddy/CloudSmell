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
def sns():
    return boto3.client("sns")


@pytest.fixture
def topic(sns):
    arn = sns.create_topic(Name="order-updates-" + uuid.uuid4().hex[:8])["TopicArn"]
    yield arn
    sns.delete_topic(TopicArn=arn)


def subscribe(sns, topic, emails=(), sms=()):
    for e in emails:
        sns.subscribe(TopicArn=topic, Protocol="email", Endpoint=e)
    for n in sms:
        sns.subscribe(TopicArn=topic, Protocol="sms", Endpoint=n)
