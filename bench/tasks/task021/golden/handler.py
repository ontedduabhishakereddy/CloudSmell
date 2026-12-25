import boto3

sfn = boto3.client("stepfunctions")


def lambda_handler(event, context):
    names = []
    # list_executions returns at most 100 executions per call.
    pages = sfn.get_paginator("list_executions").paginate(stateMachineArn=event["state_machine_arn"])
    for page in pages:
        names += [e["name"] for e in page["executions"]]
    names.sort()
    return {"executions": names, "count": len(names)}
