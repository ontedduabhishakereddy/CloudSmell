import json
import os

import boto3

STREAM = os.environ["CLICKS_STREAM"]
PUT_RECORDS_LIMIT = 500  # Kinesis put_records maximum records per request
MAX_ATTEMPTS = 5

kinesis = boto3.client("kinesis")


def lambda_handler(event, context):
    clicks = event["clicks"]
    records = [{"Data": json.dumps(c).encode(), "PartitionKey": c["user_id"]} for c in clicks]
    for start in range(0, len(records), PUT_RECORDS_LIMIT):
        pending = records[start:start + PUT_RECORDS_LIMIT]
        for _ in range(MAX_ATTEMPTS):
            resp = kinesis.put_records(StreamName=STREAM, Records=pending)
            if not resp["FailedRecordCount"]:
                break
            # Results are in request order; resend only the rejected records.
            pending = [rec for rec, res in zip(pending, resp["Records"]) if "ErrorCode" in res]
        else:
            raise RuntimeError(f"{len(pending)} clicks could not be delivered")
    return {"sent": len(clicks)}
