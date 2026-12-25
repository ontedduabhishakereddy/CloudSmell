import os

import boto3
from boto3.dynamodb.conditions import Key

table = boto3.resource("dynamodb").Table(os.environ["ORDERS_TABLE"])


def lambda_handler(event, context):
    # query returns at most 1 MB per call; follow LastEvaluatedKey to the end.
    kwargs = {"KeyConditionExpression": Key("customer_id").eq(event["customer_id"])}
    orders = []
    while True:
        resp = table.query(**kwargs)
        orders += resp["Items"]
        if "LastEvaluatedKey" not in resp:
            break
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
    return {"orders": orders, "count": len(orders)}
