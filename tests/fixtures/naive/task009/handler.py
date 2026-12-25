import boto3


def lambda_handler(event, context):
    ssm = boto3.client("ssm")  # smell: CS-004
    path = event["path"].rstrip("/")
    resp = ssm.get_parameters_by_path(Path=path, Recursive=True, WithDecryption=True)  # smell: CS-003
    return {"config": {p["Name"][len(path) + 1:]: p["Value"] for p in resp["Parameters"]}}
