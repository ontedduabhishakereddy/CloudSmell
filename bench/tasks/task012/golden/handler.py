import os

import boto3
from boto3.dynamodb.conditions import Key

table = boto3.resource("dynamodb").Table(os.environ["ORDERS_TABLE"])


def lambda_handler(event, context):
    # query returns at most 1 MB per call; follow LastEvaluatedKey to the end.
    kwargs = {
        "IndexName": "status-index",
        "KeyConditionExpression": Key("status").eq(event["status"]),
        "ProjectionExpression": "order_id",
    }
    ids = []
    while True:
        resp = table.query(**kwargs)
        ids += [item["order_id"] for item in resp["Items"]]
        if "LastEvaluatedKey" not in resp:
            break
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
    return {"order_ids": ids, "count": len(ids)}
