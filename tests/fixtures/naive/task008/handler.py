import json
import os

import boto3


def lambda_handler(event, context):
    kinesis = boto3.client("kinesis")  # smell: CS-004
    for click in event["clicks"]:
        kinesis.put_record(  # smell: CS-001
            StreamName=os.environ["CLICKS_STREAM"],
            Data=json.dumps(click).encode(),
            PartitionKey=click["user_id"],
        )
    return {"sent": len(event["clicks"])}
