import os

import boto3


def lambda_handler(event, context):
    table = boto3.resource("dynamodb").Table(os.environ["ORDERS_TABLE"])  # smell: CS-004
    for order_id in event["order_ids"]:
        table.delete_item(Key={"order_id": order_id})  # smell: CS-001
    return {"deleted": len(event["order_ids"])}
