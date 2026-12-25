import importlib.util
import os
import sys
import uuid
from pathlib import Path

import boto3
import pytest

os.environ.setdefault("ORDERS_TABLE", "orders-" + uuid.uuid4().hex[:8])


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


def make_order(i: int, status: str = "pending") -> dict:
    return {"order_id": f"o-{i}", "customer": f"c-{i % 7}", "status": status, "amount": f"{i}.99"}


def all_items(table) -> list[dict]:
    """Every item in the table, sorted by order_id."""
    items, kwargs = [], {}
    while True:
        resp = table.scan(**kwargs)
        items += resp["Items"]
        if "LastEvaluatedKey" not in resp:
            return sorted(items, key=lambda o: o["order_id"])
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
