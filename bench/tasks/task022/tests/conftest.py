import importlib.util
import os
import sys
import uuid
from pathlib import Path

import boto3
import pytest

_suffix = uuid.uuid4().hex[:8]
os.environ.setdefault("ORDERS_TABLE", "orders-" + _suffix)
os.environ.setdefault("ARCHIVE_TABLE", "orders-archive-" + _suffix)


@pytest.fixture(scope="session")
def solution():
    """The code under test: CCG_SOLUTION_DIR/handler.py."""
    path = Path(os.environ["CCG_SOLUTION_DIR"], "handler.py")
    spec = importlib.util.spec_from_file_location("solution_handler", path)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(path.parent))
    spec.loader.exec_module(module)
    return module


def _create(name):
    t = boto3.resource("dynamodb").create_table(
        TableName=name,
        KeySchema=[{"AttributeName": "customer_id", "KeyType": "HASH"},
                   {"AttributeName": "order_id", "KeyType": "RANGE"}],
        AttributeDefinitions=[{"AttributeName": "customer_id", "AttributeType": "S"},
                              {"AttributeName": "order_id", "AttributeType": "S"}],
        BillingMode="PAY_PER_REQUEST",
    )
    t.wait_until_exists()
    return t


@pytest.fixture
def tables():
    orders, archive = _create(os.environ["ORDERS_TABLE"]), _create(os.environ["ARCHIVE_TABLE"])
    yield orders, archive
    for t in (orders, archive):
        t.delete()
        t.wait_until_not_exists()


def make_order(customer, i, status, notes_kb=0):
    return {"customer_id": customer, "order_id": f"o-{i:05d}", "status": status, "notes": "x" * (notes_kb * 1024)}


def seed(table, items):
    with table.batch_writer() as batch:
        for item in items:
            batch.put_item(Item=item)


def keys(table):
    """(customer_id, order_id) of every item, sorted."""
    out, kwargs = [], {}
    while True:
        resp = table.scan(**kwargs)
        out += [(i["customer_id"], i["order_id"]) for i in resp["Items"]]
        if "LastEvaluatedKey" not in resp:
            return sorted(out)
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
