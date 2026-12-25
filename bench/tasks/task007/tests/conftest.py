import importlib.util
import json
import os
import sys
import uuid
from pathlib import Path

import boto3
import pytest

# The topic delivers to an SQS queue so the tests can read what was published.
_sns = boto3.client("sns")
_sqs = boto3.client("sqs")
_suffix = uuid.uuid4().hex[:8]
_topic_arn = _sns.create_topic(Name="order-status-" + _suffix)["TopicArn"]
_queue_url = _sqs.create_queue(QueueName="order-status-" + _suffix)["QueueUrl"]
_queue_arn = _sqs.get_queue_attributes(QueueUrl=_queue_url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
_sns.subscribe(TopicArn=_topic_arn, Protocol="sqs", Endpoint=_queue_arn,
               Attributes={"RawMessageDelivery": "true"})
os.environ["ORDERS_TOPIC_ARN"] = _topic_arn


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
def delivered():
    """Returns a function that reads every message published since the test started."""
    receive_all()  # drain anything left over
    return receive_all


def pytest_sessionfinish(session, exitstatus):
    _sns.delete_topic(TopicArn=_topic_arn)
    _sqs.delete_queue(QueueUrl=_queue_url)


def receive_all():
    """All message bodies currently in the queue, parsed as JSON."""
    bodies = []
    while True:
        msgs = _sqs.receive_message(QueueUrl=_queue_url, MaxNumberOfMessages=10, WaitTimeSeconds=0).get("Messages", [])
        if not msgs:
            return bodies
        bodies += [json.loads(m["Body"]) for m in msgs]
        _sqs.delete_message_batch(
            QueueUrl=_queue_url,
            Entries=[{"Id": str(i), "ReceiptHandle": m["ReceiptHandle"]} for i, m in enumerate(msgs)],
        )
