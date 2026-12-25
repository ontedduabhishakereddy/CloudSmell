import boto3

GET_LIMIT = 10  # SSM get_parameters maximum names per request

ssm = boto3.client("ssm")


def lambda_handler(event, context):
    names = event["names"]
    flags, missing = {}, set()
    for start in range(0, len(names), GET_LIMIT):
        resp = ssm.get_parameters(Names=names[start:start + GET_LIMIT], WithDecryption=True)
        flags.update({p["Name"]: p["Value"] for p in resp["Parameters"]})
        missing.update(resp["InvalidParameters"])
    return {"flags": flags, "missing": [n for n in names if n in missing]}
