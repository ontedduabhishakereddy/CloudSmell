import json
import os

import boto3


def lambda_handler(event, context):
    sqs = boto3.client("sqs")  # smell: CS-004
    for order in event["orders"]:
        sqs.send_message(QueueUrl=os.environ["ORDERS_QUEUE_URL"], MessageBody=json.dumps(order))  # smell: CS-001
    return {"sent": len(event["orders"])}
