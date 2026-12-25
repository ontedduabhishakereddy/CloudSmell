import os

import boto3

s3 = boto3.client("s3")


def lambda_handler(event, context):
    resp = s3.list_objects_v2(Bucket=os.environ["ARCHIVE_BUCKET"], Prefix=event["prefix"])  # smell: CS-003
    keys = sorted(o["Key"] for o in resp.get("Contents", []))
    return {"keys": keys, "count": len(keys)}
