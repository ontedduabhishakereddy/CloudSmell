import importlib.util
import os
import sys
import uuid
from pathlib import Path

import boto3
import botocore.client
import pytest

os.environ.setdefault("ORDERS_TABLE", "orders-" + uuid.uuid4().hex[:8])


@pytest.fixture(scope="session", autouse=True)
def unordered_batch_get():
    """Make BatchGetItem behave like real DynamoDB, which returns items in no
    particular order. Emulators (moto) return them in request order, which
    would let a solution that skips re-ordering pass here and fail on AWS.
    Results are reversed (deterministic, so call counts stay stable)."""
    inner = botocore.client.BaseClient._make_api_call

    def make_api_call(self, operation_name, api_params):
        result = inner(self, operation_name, api_params)
        if operation_name == "BatchGetItem":
            for items in result.get("Responses", {}).values():
                items.reverse()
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
def table():
    ddb = boto3.resource("dynamodb")
    t = ddb.create_table(
        TableName=os.environ["ORDERS_TABLE"],
        KeySchema=[{"AttributeName": "order_id", "KeyType": "HASH"}],
        AttributeDefinitions=[{"AttributeName": "order_id", "AttributeType": "S"}],
        BillingMode="PAY_PER_REQUEST",
    )
    t.wait_until_exists()
    yield t
    t.delete()
    t.wait_until_not_exists()


def make_order(i: int) -> dict:
    return {"order_id": f"o-{i}", "customer": f"c-{i % 7}", "status": "pending", "amount": f"{i}.99"}
