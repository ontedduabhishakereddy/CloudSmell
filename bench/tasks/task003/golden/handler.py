import json
import os

import boto3

QUEUE_URL = os.environ["ORDERS_QUEUE_URL"]
SEND_BATCH_LIMIT = 10  # SQS send_message_batch maximum entries per request

sqs = boto3.client("sqs")


def lambda_handler(event, context):
    orders = event["orders"]
    for start in range(0, len(orders), SEND_BATCH_LIMIT):
        chunk = orders[start:start + SEND_BATCH_LIMIT]
        entries = [{"Id": str(i), "MessageBody": json.dumps(o)} for i, o in enumerate(chunk)]
        resp = sqs.send_message_batch(QueueUrl=QUEUE_URL, Entries=entries)
        if resp.get("Failed"):
            raise RuntimeError(f"failed to send {len(resp['Failed'])} orders: {resp['Failed']}")
    return {"sent": len(orders)}
