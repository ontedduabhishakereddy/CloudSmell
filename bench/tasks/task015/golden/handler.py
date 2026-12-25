import boto3

sns = boto3.client("sns")


def lambda_handler(event, context):
    emails = []
    # list_subscriptions_by_topic returns at most 100 subscriptions per call.
    pages = sns.get_paginator("list_subscriptions_by_topic").paginate(TopicArn=event["topic_arn"])
    for page in pages:
        emails += [s["Endpoint"] for s in page["Subscriptions"] if s["Protocol"] == "email"]
    emails.sort()
    return {"emails": emails, "count": len(emails)}
