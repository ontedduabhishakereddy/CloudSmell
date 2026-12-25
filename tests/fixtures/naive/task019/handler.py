import boto3


def lambda_handler(event, context):
    ssm = boto3.client("ssm")  # smell: CS-004
    flags, missing = {}, []
    for name in event["names"]:
        try:
            flags[name] = ssm.get_parameter(Name=name, WithDecryption=True)["Parameter"]["Value"]  # smell: CS-001
        except ssm.exceptions.ParameterNotFound:
            missing.append(name)
    return {"flags": flags, "missing": missing}
