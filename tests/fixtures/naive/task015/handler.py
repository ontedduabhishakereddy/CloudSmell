import boto3


def lambda_handler(event, context):
    sns = boto3.client("sns")  # smell: CS-004
    resp = sns.list_subscriptions_by_topic(TopicArn=event["topic_arn"])  # smell: CS-003
    emails = sorted(s["Endpoint"] for s in resp["Subscriptions"] if s["Protocol"] == "email")
    return {"emails": emails, "count": len(emails)}
