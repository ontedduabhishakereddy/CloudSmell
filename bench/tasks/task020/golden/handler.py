import boto3

secrets = boto3.client("secretsmanager")


def lambda_handler(event, context):
    prefix = event["prefix"]
    names = []
    # list_secrets returns at most 100 secrets per call; the name filter is
    # applied by the service, the startswith check keeps the result exact.
    pages = secrets.get_paginator("list_secrets").paginate(Filters=[{"Key": "name", "Values": [prefix]}])
    for page in pages:
        names += [s["Name"] for s in page["SecretList"] if s["Name"].startswith(prefix)]
    names.sort()
    return {"names": names, "count": len(names)}
