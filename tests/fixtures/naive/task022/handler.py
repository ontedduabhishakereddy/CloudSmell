import os

import boto3
from boto3.dynamodb.conditions import Key


def lambda_handler(event, context):
    ddb = boto3.resource("dynamodb")  # smell: CS-004
    orders = ddb.Table(os.environ["ORDERS_TABLE"])
    archive = ddb.Table(os.environ["ARCHIVE_TABLE"])
    resp = orders.query(KeyConditionExpression=Key("customer_id").eq(event["customer_id"]))  # smell: CS-003
    moved = 0
    for item in resp["Items"]:
        if item["status"] == "closed":
            archive.put_item(Item=item)  # smell: CS-001
            orders.delete_item(Key={"customer_id": item["customer_id"], "order_id": item["order_id"]})  # smell: CS-001
            moved += 1
    return {"archived": moved}
