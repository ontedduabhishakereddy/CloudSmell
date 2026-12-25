import os

import boto3
from boto3.dynamodb.conditions import Attr, Key

ddb = boto3.resource("dynamodb")
orders = ddb.Table(os.environ["ORDERS_TABLE"])
archive = ddb.Table(os.environ["ARCHIVE_TABLE"])


def lambda_handler(event, context):
    # query returns at most 1 MB per call; follow LastEvaluatedKey to the end.
    kwargs = {
        "KeyConditionExpression": Key("customer_id").eq(event["customer_id"]),
        "FilterExpression": Attr("status").eq("closed"),
    }
    closed = []
    while True:
        resp = orders.query(**kwargs)
        closed += resp["Items"]
        if "LastEvaluatedKey" not in resp:
            break
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
    # Archive first, then delete, each in BatchWriteItem requests of 25.
    with archive.batch_writer() as batch:
        for item in closed:
            batch.put_item(Item=item)
    with orders.batch_writer() as batch:
        for item in closed:
            batch.delete_item(Key={"customer_id": item["customer_id"], "order_id": item["order_id"]})
    return {"archived": len(closed)}
