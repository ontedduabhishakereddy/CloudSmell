import json
import os

import boto3

TOPIC_ARN = os.environ["ORDERS_TOPIC_ARN"]
PUBLISH_BATCH_LIMIT = 10  # SNS publish_batch maximum entries per request

sns = boto3.client("sns")


def lambda_handler(event, context):
    notifications = event["notifications"]
    for start in range(0, len(notifications), PUBLISH_BATCH_LIMIT):
        chunk = notifications[start:start + PUBLISH_BATCH_LIMIT]
        entries = [{"Id": str(i), "Message": json.dumps(n)} for i, n in enumerate(chunk)]
        resp = sns.publish_batch(TopicArn=TOPIC_ARN, PublishBatchRequestEntries=entries)
        if resp.get("Failed"):
            raise RuntimeError(f"failed to publish {len(resp['Failed'])} notifications: {resp['Failed']}")
    return {"published": len(notifications)}
