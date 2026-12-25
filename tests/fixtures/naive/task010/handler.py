import boto3


def lambda_handler(event, context):
    client = boto3.client("secretsmanager")  # smell: CS-004
    secrets, missing = {}, []
    for secret_id in event["secret_ids"]:
        try:
            secrets[secret_id] = client.get_secret_value(SecretId=secret_id)["SecretString"]  # smell: CS-001
        except client.exceptions.ResourceNotFoundException:
            missing.append(secret_id)
    return {"secrets": secrets, "missing": missing}
