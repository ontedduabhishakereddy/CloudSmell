import os

import boto3

TABLE = os.environ["ORDERS_TABLE"]
BATCH_GET_LIMIT = 100  # DynamoDB batch_get_item maximum keys per request

dynamodb = boto3.resource("dynamodb")


def lambda_handler(event, context):
    ids = event["order_ids"]
    found = {}
    for start in range(0, len(ids), BATCH_GET_LIMIT):
        request = {TABLE: {"Keys": [{"order_id": i} for i in ids[start:start + BATCH_GET_LIMIT]]}}
        while request:
            resp = dynamodb.batch_get_item(RequestItems=request)
            for item in resp["Responses"].get(TABLE, []):
                found[item["order_id"]] = item
            request = resp.get("UnprocessedKeys")
    return {
        "orders": [found[i] for i in ids if i in found],
        "missing": [i for i in ids if i not in found],
    }
