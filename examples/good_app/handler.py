"""Lambda: archive a batch of orders to S3 (known-good version)."""

import json
import os

import boto3

BUCKET = os.environ.get("ARCHIVE_BUCKET", "order-archive")
s3 = boto3.client("s3")  # created once, reused across warm invocations


def lambda_handler(event, context):
    orders = event["orders"]
    # One object per batch (JSON Lines) instead of one PUT per order.
    body = "\n".join(json.dumps(o) for o in orders)
    s3.put_object(Bucket=BUCKET, Key=f"orders/batch-{context.aws_request_id}.jsonl", Body=body)

    total = 0
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix="orders/"):
        total += page.get("KeyCount", 0)
    return {"archived": len(orders), "total_in_archive": total}
