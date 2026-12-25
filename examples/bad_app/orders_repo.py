"""DynamoDB access for orders (known-bad version)."""

import os

import boto3

TABLE = os.environ.get("ORDERS_TABLE", "orders")


def get_orders(order_ids):
    orders = []
    for order_id in order_ids:
        dynamodb = boto3.resource("dynamodb")  # smell: CS-004
        table = dynamodb.Table(TABLE)
        item = table.get_item(Key={"id": order_id}).get("Item")  # smell: CS-001
        if item:
            orders.append(item)
    return orders


def all_pending_orders():
    table = boto3.resource("dynamodb").Table(TABLE)
    resp = table.scan()  # smell: CS-003
    return [o for o in resp["Items"] if o.get("status") == "pending"]
