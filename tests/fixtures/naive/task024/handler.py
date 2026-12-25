from datetime import datetime, timedelta, timezone

import boto3


def lambda_handler(event, context):
    cloudwatch = boto3.client("cloudwatch")  # smell: CS-004
    end = datetime.now(timezone.utc)
    totals = {}
    for store in event["stores"]:
        resp = cloudwatch.get_metric_statistics(  # smell: CS-001
            Namespace=event["namespace"],
            MetricName=event["metric_name"],
            Dimensions=[{"Name": "Store", "Value": store}],
            StartTime=end - timedelta(days=1),
            EndTime=end,
            Period=86400,
            Statistics=["Sum"],
        )
        totals[store] = float(sum(p["Sum"] for p in resp["Datapoints"]))
    return {"totals": totals}
