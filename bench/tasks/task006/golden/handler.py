import os

import boto3

BUCKET = os.environ["DATA_BUCKET"]
DELETE_LIMIT = 1000  # S3 delete_objects maximum keys per request

s3 = boto3.client("s3")


def lambda_handler(event, context):
    prefix = f"customers/{event['customer_id']}/"
    keys = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=prefix):
        keys += [{"Key": o["Key"]} for o in page.get("Contents", [])]
    for start in range(0, len(keys), DELETE_LIMIT):
        resp = s3.delete_objects(
            Bucket=BUCKET, Delete={"Objects": keys[start:start + DELETE_LIMIT], "Quiet": True}
        )
        if resp.get("Errors"):
            raise RuntimeError(f"failed to delete {len(resp['Errors'])} objects: {resp['Errors']}")
    return {"deleted": len(keys)}
