import os

import boto3
from boto3.dynamodb.conditions import Key


def lambda_handler(event, context):
    table = boto3.resource("dynamodb").Table(os.environ["ORDERS_TABLE"])  # smell: CS-004
    resp = table.query(IndexName="status-index", KeyConditionExpression=Key("status").eq(event["status"]))  # smell: CS-003
    ids = [item["order_id"] for item in resp["Items"]]
    return {"order_ids": ids, "count": len(ids)}
