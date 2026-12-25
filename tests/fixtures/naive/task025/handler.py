import boto3


def lambda_handler(event, context):
    ssm = boto3.client("ssm")  # smell: CS-004
    deleted, missing = [], []
    for name in event["names"]:
        try:
            ssm.delete_parameter(Name=name)  # smell: CS-001
            deleted.append(name)
        except ssm.exceptions.ParameterNotFound:
            missing.append(name)
    return {"deleted": deleted, "missing": missing}
