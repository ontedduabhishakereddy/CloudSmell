import os

import boto3

GROUP = os.environ["AUDIT_LOG_GROUP"]

logs = boto3.client("logs")


def lambda_handler(event, context):
    events = event["events"]
    if not events:
        return {"written": 0}
    try:
        logs.create_log_stream(logGroupName=GROUP, logStreamName=event["stream"])
    except logs.exceptions.ResourceAlreadyExistsException:
        pass
    # One request for the whole batch (up to 10,000 events); events in a
    # request must be in chronological order.
    batch = sorted(({"timestamp": e["timestamp"], "message": e["message"]} for e in events), key=lambda e: e["timestamp"])
    logs.put_log_events(logGroupName=GROUP, logStreamName=event["stream"], logEvents=batch)
    return {"written": len(events)}
