import boto3

ssm = boto3.client("ssm")


def lambda_handler(event, context):
    path = event["path"].rstrip("/")
    config = {}
    # get_parameters_by_path returns at most 10 parameters per call.
    pages = ssm.get_paginator("get_parameters_by_path").paginate(
        Path=path, Recursive=True, WithDecryption=True
    )
    for page in pages:
        for param in page["Parameters"]:
            config[param["Name"][len(path) + 1:]] = param["Value"]
    return {"config": config}
