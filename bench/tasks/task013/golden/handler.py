import os

import boto3

BUCKET = os.environ["DATA_BUCKET"]

s3 = boto3.client("s3")


def lambda_handler(event, context):
    files = size = 0
    # The listing already includes each object's size: no per-object request.
    pages = s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=f"customers/{event['customer_id']}/")
    for page in pages:
        for obj in page.get("Contents", []):
            files += 1
            size += obj["Size"]
    return {"files": files, "bytes": size}
