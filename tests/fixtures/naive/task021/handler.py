import boto3


def lambda_handler(event, context):
    sfn = boto3.client("stepfunctions")  # smell: CS-004
    resp = sfn.list_executions(stateMachineArn=event["state_machine_arn"])  # smell: CS-003
    names = sorted(e["name"] for e in resp["executions"])
    return {"executions": names, "count": len(names)}
