import os

import boto3

STREAM = os.environ["LOG_DELIVERY_STREAM"]
BATCH_LIMIT = 500  # Firehose put_record_batch maximum records per request

firehose = boto3.client("firehose")


def lambda_handler(event, context):
    lines = event["lines"]
    for start in range(0, len(lines), BATCH_LIMIT):
        records = [{"Data": (line + "\n").encode()} for line in lines[start:start + BATCH_LIMIT]]
        resp = firehose.put_record_batch(DeliveryStreamName=STREAM, Records=records)
        if resp["FailedPutCount"]:
            raise RuntimeError(f"{resp['FailedPutCount']} log lines were rejected")
    return {"shipped": len(lines)}
