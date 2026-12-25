import boto3

DELETE_LIMIT = 10  # SSM delete_parameters maximum names per request

ssm = boto3.client("ssm")


def lambda_handler(event, context):
    names = event["names"]
    deleted, missing = set(), set()
    for start in range(0, len(names), DELETE_LIMIT):
        resp = ssm.delete_parameters(Names=names[start:start + DELETE_LIMIT])
        deleted.update(resp["DeletedParameters"])
        missing.update(resp["InvalidParameters"])
    return {"deleted": [n for n in names if n in deleted], "missing": [n for n in names if n in missing]}
