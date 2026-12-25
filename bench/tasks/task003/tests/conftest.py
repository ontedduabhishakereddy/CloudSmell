import importlib.util
import json
import os
import sys
import uuid
from pathlib import Path

import boto3
import pytest

_sqs = boto3.client("sqs")
_queue_url = _sqs.create_queue(QueueName="orders-" + uuid.uuid4().hex[:8])["QueueUrl"]
os.environ["ORDERS_QUEUE_URL"] = _queue_url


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
def queue():
    # Drain instead of purge_queue: SQS allows only one purge per 60 seconds.
    receive_all(_queue_url)
    return _queue_url


def pytest_sessionfinish(session, exitstatus):
    _sqs.delete_queue(QueueUrl=_queue_url)


def receive_all(queue_url):
    """All message bodies currently in the queue, parsed as JSON."""
    bodies = []
    while True:
        msgs = _sqs.receive_message(QueueUrl=queue_url, MaxNumberOfMessages=10, WaitTimeSeconds=0).get("Messages", [])
        if not msgs:
            return bodies
        bodies += [json.loads(m["Body"]) for m in msgs]
        _sqs.delete_message_batch(
            QueueUrl=queue_url,
            Entries=[{"Id": str(i), "ReceiptHandle": m["ReceiptHandle"]} for i, m in enumerate(msgs)],
        )
