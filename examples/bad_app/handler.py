"""Lambda: archive a batch of orders to S3 (known-bad version)."""

import json
import os

import boto3

BUCKET = os.environ.get("ARCHIVE_BUCKET", "order-archive")


def lambda_handler(event, context):
    s3 = boto3.client("s3")  # smell: CS-004

    for order in event["orders"]:
        s3.put_object(  # smell: CS-001
            Bucket=BUCKET,
            Key=f"orders/{order['id']}.json",
            Body=json.dumps(order),
        )

    resp = s3.list_objects_v2(Bucket=BUCKET, Prefix="orders/")  # smell: CS-003
    return {"archived": len(event["orders"]), "total_in_archive": resp.get("KeyCount", 0)}
