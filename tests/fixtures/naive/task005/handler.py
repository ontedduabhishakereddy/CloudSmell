import os

import boto3
from boto3.dynamodb.conditions import Key


def lambda_handler(event, context):
    table = boto3.resource("dynamodb").Table(os.environ["ORDERS_TABLE"])  # smell: CS-004
    resp = table.query(KeyConditionExpression=Key("customer_id").eq(event["customer_id"]))  # smell: CS-003
    return {"orders": resp["Items"], "count": len(resp["Items"])}
