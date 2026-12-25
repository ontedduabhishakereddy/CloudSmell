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
    t = boto3.resource("dynamodb").create_table(
        TableName=os.environ["ORDERS_TABLE"],
        KeySchema=[{"AttributeName": "order_id", "KeyType": "HASH"}],
        AttributeDefinitions=[
            {"AttributeName": "order_id", "AttributeType": "S"},
            {"AttributeName": "status", "AttributeType": "S"},
            {"AttributeName": "created_at", "AttributeType": "S"},
        ],
        GlobalSecondaryIndexes=[{
            "IndexName": "status-index",
            "KeySchema": [{"AttributeName": "status", "KeyType": "HASH"},
                          {"AttributeName": "created_at", "KeyType": "RANGE"}],
            "Projection": {"ProjectionType": "ALL"},
        }],
        BillingMode="PAY_PER_REQUEST",
    )
    t.wait_until_exists()
    yield t
    t.delete()
    t.wait_until_not_exists()


def make_order(i: int, status: str, notes_kb: int = 0) -> dict:
    return {
        "order_id": f"o-{i:05d}",
        "status": status,
        "created_at": f"2026-11-{1 + i // 1440:02d}T{(i // 60) % 24:02d}:{i % 60:02d}:00Z",
        "notes": "x" * (notes_kb * 1024),
    }


def seed(table, orders):
    with table.batch_writer() as batch:
        for order in orders:
            batch.put_item(Item=order)
