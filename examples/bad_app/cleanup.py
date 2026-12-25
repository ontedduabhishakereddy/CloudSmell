"""Delete archived orders older than a cutoff (known-bad version)."""

import os

import boto3

BUCKET = os.environ.get("ARCHIVE_BUCKET", "order-archive")
s3 = boto3.resource("s3")


def delete_archived(prefix="orders/"):
    bucket = s3.Bucket(BUCKET)
    deleted = 0
    for obj in bucket.objects.filter(Prefix=prefix):
        obj.delete()  # smell: CS-001
        deleted += 1
    return deleted
