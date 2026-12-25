import os

import boto3


def lambda_handler(event, context):
    s3 = boto3.client("s3")  # smell: CS-004
    bucket = os.environ["DATA_BUCKET"]
    files = size = 0
    pages = s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=f"customers/{event['customer_id']}/")
    for page in pages:
        for obj in page.get("Contents", []):
            head = s3.head_object(Bucket=bucket, Key=obj["Key"])  # smell: CS-001
            files += 1
            size += head["ContentLength"]
    return {"files": files, "bytes": size}
