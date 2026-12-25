import os

import boto3

table = boto3.resource("dynamodb").Table(os.environ["ORDERS_TABLE"])


def lambda_handler(event, context):
    ids = event["order_ids"]
    # batch_writer sends BatchWriteItem requests of up to 25 deletes and
    # resends any unprocessed items.
    with table.batch_writer() as batch:
        for order_id in ids:
            batch.delete_item(Key={"order_id": order_id})
    return {"deleted": len(ids)}
