import boto3


def lambda_handler(event, context):
    logs = boto3.client("logs")  # smell: CS-004
    resp = logs.describe_log_streams(logGroupName=event["log_group"], logStreamNamePrefix=event["prefix"])  # smell: CS-003
    names = sorted(s["logStreamName"] for s in resp["logStreams"])
    return {"streams": names, "count": len(names)}
