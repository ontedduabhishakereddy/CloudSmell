import importlib.util
import os
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import boto3
import botocore.client
import botocore.exceptions
import pytest

os.environ.setdefault("DATA_BUCKET", "customer-data-" + uuid.uuid4().hex[:8])

DELETE_OBJECTS_LIMIT = 1000


@pytest.fixture(scope="session", autouse=True)
def delete_objects_limit():
    """Make DeleteObjects reject more than 1,000 keys, as real S3 does. Emulators
    (moto) accept any number, which would let a solution that ignores the
    limit pass here and fail on AWS."""
    inner = botocore.client.BaseClient._make_api_call

    def make_api_call(self, operation_name, api_params):
        if operation_name == "DeleteObjects":
            n = len(api_params.get("Delete", {}).get("Objects", []))
            if n > DELETE_OBJECTS_LIMIT:
                raise botocore.exceptions.ClientError(
                    {"Error": {"Code": "MalformedXML",
                               "Message": f"DeleteObjects accepts at most {DELETE_OBJECTS_LIMIT} keys, got {n}"}},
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


@pytest.fixture(scope="session")
def s3():
    return boto3.client("s3")


@pytest.fixture
def bucket(s3):
    name = os.environ["DATA_BUCKET"]
    s3.create_bucket(Bucket=name)
    yield name
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=name):
        objs = [{"Key": o["Key"]} for o in page.get("Contents", [])]
        if objs:
            s3.delete_objects(Bucket=name, Delete={"Objects": objs, "Quiet": True})
    s3.delete_bucket(Bucket=name)


def put_keys(s3, bucket, keys):
    with ThreadPoolExecutor(max_workers=16) as pool:
        list(pool.map(lambda k: s3.put_object(Bucket=bucket, Key=k, Body=b"{}"), keys))


def all_keys(s3, bucket):
    keys = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket):
        keys += [o["Key"] for o in page.get("Contents", [])]
    return sorted(keys)
