import os

import boto3

table = boto3.resource("dynamodb").Table(os.environ["ORDERS_TABLE"])


def lambda_handler(event, context):
    orders = event["orders"]
    # batch_writer sends BatchWriteItem requests of up to 25 items and
    # resends any unprocessed items.
    with table.batch_writer() as batch:
        for order in orders:
            batch.put_item(Item=order)
    return {"saved": len(orders)}
