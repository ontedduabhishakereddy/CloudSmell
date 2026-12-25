import os

import boto3


def lambda_handler(event, context):
    logs = boto3.client("logs")  # smell: CS-004
    group = os.environ["AUDIT_LOG_GROUP"]
    if not event["events"]:
        return {"written": 0}
    try:
        logs.create_log_stream(logGroupName=group, logStreamName=event["stream"])
    except logs.exceptions.ResourceAlreadyExistsException:
        pass
    for e in event["events"]:
        logs.put_log_events(  # smell: CS-001
            logGroupName=group,
            logStreamName=event["stream"],
            logEvents=[{"timestamp": e["timestamp"], "message": e["message"]}],
        )
    return {"written": len(event["events"])}
