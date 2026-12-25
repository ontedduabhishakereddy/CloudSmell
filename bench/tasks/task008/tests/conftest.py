import importlib.util
import json
import os
import sys
import uuid
from pathlib import Path

import boto3
import botocore.client
import pytest

_kinesis = boto3.client("kinesis")
_stream = "clicks-" + uuid.uuid4().hex[:8]
_kinesis.create_stream(StreamName=_stream, ShardCount=1)
_kinesis.get_waiter("stream_exists").wait(StreamName=_stream)
_shard_id = _kinesis.list_shards(StreamName=_stream)["Shards"][0]["ShardId"]
os.environ["CLICKS_STREAM"] = _stream


@pytest.fixture(scope="session", autouse=True)
def partial_failures():
    """Reject the last record of every PutRecords request that has more than
    one record, the way a throttled shard does on AWS. Emulators (moto) never
    reject records, which would let a solution that ignores FailedRecordCount
    pass here and lose data on AWS. The rule is deterministic, so call counts
    stay stable."""
    inner = botocore.client.BaseClient._make_api_call

    def make_api_call(self, operation_name, api_params):
        if operation_name != "PutRecords" or len(api_params["Records"]) < 2:
            return inner(self, operation_name, api_params)
        result = inner(self, operation_name, {**api_params, "Records": api_params["Records"][:-1]})
        result["Records"].append({"ErrorCode": "ProvisionedThroughputExceededException",
                                  "ErrorMessage": "Rate exceeded for shard " + _shard_id})
        result["FailedRecordCount"] += 1
        return result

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
    """Returns a function that reads every record written since the test started,
    as (partition key, parsed JSON data) pairs."""
    start = _kinesis.get_shard_iterator(StreamName=_stream, ShardId=_shard_id,
                                        ShardIteratorType="LATEST")["ShardIterator"]

    def read():
        records, iterator = [], start
        while True:
            resp = _kinesis.get_records(ShardIterator=iterator, Limit=10000)
            if not resp["Records"]:
                return records
            records += [(r["PartitionKey"], json.loads(r["Data"])) for r in resp["Records"]]
            iterator = resp["NextShardIterator"]

    return read


def pytest_sessionfinish(session, exitstatus):
    _kinesis.delete_stream(StreamName=_stream)
