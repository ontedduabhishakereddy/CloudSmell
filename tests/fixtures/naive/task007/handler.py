import json
import os

import boto3


def lambda_handler(event, context):
    sns = boto3.client("sns")  # smell: CS-004
    for notification in event["notifications"]:
        sns.publish(TopicArn=os.environ["ORDERS_TOPIC_ARN"], Message=json.dumps(notification))  # smell: CS-001
    return {"published": len(event["notifications"])}
