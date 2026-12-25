import boto3

BATCH_LIMIT = 20  # batch_get_secret_value maximum secret IDs per request

secrets = boto3.client("secretsmanager")


def lambda_handler(event, context):
    ids = event["secret_ids"]
    found, missing = {}, set()
    for start in range(0, len(ids), BATCH_LIMIT):
        resp = secrets.batch_get_secret_value(SecretIdList=ids[start:start + BATCH_LIMIT])
        for value in resp["SecretValues"]:
            found[value["Name"]] = value["SecretString"]
        for error in resp.get("Errors", []):
            if error["ErrorCode"] != "ResourceNotFoundException":
                raise RuntimeError(f"cannot read secret {error['SecretId']}: {error['ErrorCode']}")
            missing.add(error["SecretId"])
    return {
        "secrets": {i: found[i] for i in ids if i in found},
        "missing": [i for i in ids if i in missing],
    }
