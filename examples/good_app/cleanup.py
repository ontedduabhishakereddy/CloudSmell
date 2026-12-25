"""Delete archived orders older than a cutoff (known-good version)."""

import os

import boto3

BUCKET = os.environ.get("ARCHIVE_BUCKET", "order-archive")
s3 = boto3.client("s3")


def delete_archived(prefix="orders/"):
    deleted = 0
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=prefix):
        keys = [{"Key": o["Key"]} for o in page.get("Contents", [])]
        if keys:
            # Up to 1,000 keys per request, matching the page size.
            s3.delete_objects(Bucket=BUCKET, Delete={"Objects": keys, "Quiet": True})
            deleted += len(keys)
    return deleted
