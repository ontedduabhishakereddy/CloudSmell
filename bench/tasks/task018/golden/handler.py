import boto3

logs = boto3.client("logs")


def lambda_handler(event, context):
    names = []
    # describe_log_streams returns at most 50 streams per call.
    pages = logs.get_paginator("describe_log_streams").paginate(
        logGroupName=event["log_group"], logStreamNamePrefix=event["prefix"]
    )
    for page in pages:
        names += [s["logStreamName"] for s in page["logStreams"]]
    names.sort()
    return {"streams": names, "count": len(names)}
