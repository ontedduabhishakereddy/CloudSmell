import importlib.util
import os
import sys
import uuid
from pathlib import Path

import boto3
import botocore.client
import botocore.exceptions
import pytest

_sqs = boto3.client("sqs")
_queue_url = _sqs.create_queue(QueueName="orders-" + uuid.uuid4().hex[:8])["QueueUrl"]
os.environ["ORDERS_QUEUE_URL"] = _queue_url

BATCH_LIMIT = 10


@pytest.fixture(scope="session", autouse=True)
def batch_limit():
    """Make DeleteMessageBatch reject more than 10 entries, as SQS does.
    Emulators (moto) accept any number, which would let a solution that
    ignores the limit pass here and fail on AWS."""
    inner = botocore.client.BaseClient._make_api_call

    def make_api_call(self, operation_name, api_params):
        if operation_name == "DeleteMessageBatch" and len(api_params.get("Entries", [])) > BATCH_LIMIT:
            raise botocore.exceptions.ClientError(
                {"Error": {"Code": "AWS.SimpleQueueService.TooManyEntriesInBatchRequest",
                           "Message": f"Maximum number of entries per request are {BATCH_LIMIT}"}},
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
def received():
    """Returns a function that sends n messages and receives them all: their receipt handles.
    Every message it created is deleted after the test."""
    purge()
    created = []

    def make(n):
        for start in range(0, n, 10):
            _sqs.send_message_batch(QueueUrl=_queue_url, Entries=[
                {"Id": str(i), "MessageBody": f"order-{start + i}"} for i in range(min(10, n - start))])
        handles = []
        while len(handles) < n:
            msgs = _sqs.receive_message(QueueUrl=_queue_url, MaxNumberOfMessages=10, VisibilityTimeout=300).get("Messages", [])
            handles += [m["ReceiptHandle"] for m in msgs]
        created.extend(handles)
        return handles

    yield make
    for start in range(0, len(created), 10):  # messages the test left in flight
        _sqs.delete_message_batch(QueueUrl=_queue_url, Entries=[
            {"Id": str(i), "ReceiptHandle": h} for i, h in enumerate(created[start:start + 10])])


def messages_left():
    attrs = _sqs.get_queue_attributes(
        QueueUrl=_queue_url,
        AttributeNames=["ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible"],
    )["Attributes"]
    return int(attrs["ApproximateNumberOfMessages"]) + int(attrs["ApproximateNumberOfMessagesNotVisible"])


def purge():
    while True:
        msgs = _sqs.receive_message(QueueUrl=_queue_url, MaxNumberOfMessages=10, WaitTimeSeconds=0).get("Messages", [])
        if not msgs:
            return
        _sqs.delete_message_batch(QueueUrl=_queue_url, Entries=[
            {"Id": str(i), "ReceiptHandle": m["ReceiptHandle"]} for i, m in enumerate(msgs)])


def pytest_sessionfinish(session, exitstatus):
    _sqs.delete_queue(QueueUrl=_queue_url)
