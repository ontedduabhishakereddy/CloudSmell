import os

import boto3


def lambda_handler(event, context):
    table = boto3.resource("dynamodb").Table(os.environ["ORDERS_TABLE"])  # smell: CS-004
    orders, missing = [], []
    for order_id in event["order_ids"]:
        item = table.get_item(Key={"order_id": order_id}).get("Item")  # smell: CS-001
        if item:
            orders.append(item)
        else:
            missing.append(order_id)
    return {"orders": orders, "missing": missing}
