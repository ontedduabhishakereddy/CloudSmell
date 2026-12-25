import os

import boto3


def lambda_handler(event, context):
    sqs = boto3.client("sqs")  # smell: CS-004
    for handle in event["receipt_handles"]:
        sqs.delete_message(QueueUrl=os.environ["ORDERS_QUEUE_URL"], ReceiptHandle=handle)  # smell: CS-001
    return {"deleted": len(event["receipt_handles"])}
