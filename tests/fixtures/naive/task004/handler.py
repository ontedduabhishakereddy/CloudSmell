import os

import boto3


def lambda_handler(event, context):
    table = boto3.resource("dynamodb").Table(os.environ["ORDERS_TABLE"])  # smell: CS-004
    for order in event["orders"]:
        table.put_item(Item=order)  # smell: CS-001
    return {"saved": len(event["orders"])}
