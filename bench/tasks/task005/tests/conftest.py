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
        KeySchema=[
            {"AttributeName": "customer_id", "KeyType": "HASH"},
            {"AttributeName": "order_id", "KeyType": "RANGE"},
        ],
        AttributeDefinitions=[
            {"AttributeName": "customer_id", "AttributeType": "S"},
            {"AttributeName": "order_id", "AttributeType": "S"},
        ],
        BillingMode="PAY_PER_REQUEST",
    )
    t.wait_until_exists()
    yield t
    t.delete()
    t.wait_until_not_exists()


def make_order(customer: str, i: int, notes_kb: int = 0) -> dict:
    return {
        "customer_id": customer,
        "order_id": f"o-{i:05d}",
        "status": "shipped",
        "amount": f"{i}.99",
        "notes": "x" * (notes_kb * 1024),
    }


def seed(table, orders):
    with table.batch_writer() as batch:
        for order in orders:
            batch.put_item(Item=order)
