"""DynamoDB access for orders (known-good version)."""

import os

import boto3

TABLE = os.environ.get("ORDERS_TABLE", "orders")
BATCH_GET_LIMIT = 100  # DynamoDB batch_get_item maximum keys per request

dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table(TABLE)


def get_orders(order_ids):
    orders = []
    ids = list(order_ids)
    for start in range(0, len(ids), BATCH_GET_LIMIT):
        request = {TABLE: {"Keys": [{"id": i} for i in ids[start:start + BATCH_GET_LIMIT]]}}
        while request:
            resp = dynamodb.batch_get_item(RequestItems=request)
            orders += resp["Responses"].get(TABLE, [])
            request = resp.get("UnprocessedKeys")
    return orders


def all_pending_orders():
    orders = []
    kwargs = {}
    while True:
        resp = table.scan(**kwargs)
        orders += [o for o in resp["Items"] if o.get("status") == "pending"]
        if "LastEvaluatedKey" not in resp:
            return orders
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
