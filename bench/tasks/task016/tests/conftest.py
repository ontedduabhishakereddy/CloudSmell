import importlib.util
import os
import sys
import uuid
from pathlib import Path

import boto3
import botocore.client
import botocore.exceptions
import pytest

# The delivery stream writes to an S3 bucket so the tests can read what was delivered.
_s3 = boto3.client("s3")
_firehose = boto3.client("firehose")
_suffix = uuid.uuid4().hex[:8]
_bucket = "log-archive-" + _suffix
_s3.create_bucket(Bucket=_bucket)
_role = "arn:aws:iam::123456789012:role/firehose-delivery"
_stream = "app-logs-" + _suffix
_firehose.create_delivery_stream(
    DeliveryStreamName=_stream,
    S3DestinationConfiguration={"RoleARN": _role, "BucketARN": f"arn:aws:s3:::{_bucket}"},
)
os.environ["LOG_DELIVERY_STREAM"] = _stream

BATCH_LIMIT = 500


@pytest.fixture(scope="session", autouse=True)
def batch_limit():
    """Make PutRecordBatch reject more than 500 records, as Firehose does.
    Emulators (moto) accept any number, which would let a solution that
    ignores the limit pass here and fail on AWS."""
    inner = botocore.client.BaseClient._make_api_call

    def make_api_call(self, operation_name, api_params):
        if operation_name == "PutRecordBatch" and len(api_params.get("Records", [])) > BATCH_LIMIT:
            raise botocore.exceptions.ClientError(
                {"Error": {"Code": "ValidationException",
                           "Message": f"Records accepts at most {BATCH_LIMIT} records"}},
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
def delivered():
    """Returns a function that reads every line delivered since the test started.
    (moto delivers immediately; on AWS Firehose buffers before writing to S3.)"""
    _clear()

    def read():
        lines = []
        for page in _s3.get_paginator("list_objects_v2").paginate(Bucket=_bucket):
            for obj in page.get("Contents", []):
                lines += _s3.get_object(Bucket=_bucket, Key=obj["Key"])["Body"].read().decode().splitlines()
        return sorted(lines)

    return read


def _clear():
    for page in _s3.get_paginator("list_objects_v2").paginate(Bucket=_bucket):
        objs = [{"Key": o["Key"]} for o in page.get("Contents", [])]
        if objs:
            _s3.delete_objects(Bucket=_bucket, Delete={"Objects": objs, "Quiet": True})


def pytest_sessionfinish(session, exitstatus):
    _firehose.delete_delivery_stream(DeliveryStreamName=_stream)
    _clear()
    _s3.delete_bucket(Bucket=_bucket)
