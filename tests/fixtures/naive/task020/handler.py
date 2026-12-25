import boto3


def lambda_handler(event, context):
    client = boto3.client("secretsmanager")  # smell: CS-004
    resp = client.list_secrets(Filters=[{"Key": "name", "Values": [event["prefix"]]}])  # smell: CS-003
    names = sorted(s["Name"] for s in resp["SecretList"] if s["Name"].startswith(event["prefix"]))
    return {"names": names, "count": len(names)}
