import os

import boto3

BUCKET = os.environ["ARCHIVE_BUCKET"]

s3 = boto3.client("s3")


def lambda_handler(event, context):
    keys = []
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=BUCKET, Prefix=event["prefix"]):
        keys += [o["Key"] for o in page.get("Contents", [])]
    keys.sort()
    return {"keys": keys, "count": len(keys)}
