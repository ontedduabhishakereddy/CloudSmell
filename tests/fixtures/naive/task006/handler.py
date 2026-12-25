import os

import boto3


def lambda_handler(event, context):
    s3 = boto3.client("s3")  # smell: CS-004
    bucket = os.environ["DATA_BUCKET"]
    prefix = f"customers/{event['customer_id']}/"
    deleted = 0
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            s3.delete_object(Bucket=bucket, Key=obj["Key"])  # smell: CS-001
            deleted += 1
    return {"deleted": deleted}
