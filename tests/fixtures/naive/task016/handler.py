import os

import boto3


def lambda_handler(event, context):
    firehose = boto3.client("firehose")  # smell: CS-004
    for line in event["lines"]:
        firehose.put_record(DeliveryStreamName=os.environ["LOG_DELIVERY_STREAM"], Record={"Data": (line + "\n").encode()})  # smell: CS-001
    return {"shipped": len(event["lines"])}
