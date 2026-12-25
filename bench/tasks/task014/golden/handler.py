import os

import boto3

QUEUE_URL = os.environ["ORDERS_QUEUE_URL"]
DELETE_BATCH_LIMIT = 10  # SQS delete_message_batch maximum entries per request

sqs = boto3.client("sqs")


def lambda_handler(event, context):
    handles = event["receipt_handles"]
    for start in range(0, len(handles), DELETE_BATCH_LIMIT):
        chunk = handles[start:start + DELETE_BATCH_LIMIT]
        entries = [{"Id": str(i), "ReceiptHandle": h} for i, h in enumerate(chunk)]
        resp = sqs.delete_message_batch(QueueUrl=QUEUE_URL, Entries=entries)
        if resp.get("Failed"):
            raise RuntimeError(f"failed to delete {len(resp['Failed'])} messages: {resp['Failed']}")
    return {"deleted": len(handles)}
