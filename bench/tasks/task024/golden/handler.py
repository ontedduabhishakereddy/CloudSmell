from datetime import datetime, timedelta, timezone

import boto3

QUERY_LIMIT = 500  # get_metric_data maximum queries per request
DAY = 86400

cloudwatch = boto3.client("cloudwatch")


def lambda_handler(event, context):
    stores = event["stores"]
    end = datetime.now(timezone.utc)
    start = end - timedelta(seconds=DAY)
    totals = {s: 0.0 for s in stores}
    for first in range(0, len(stores), QUERY_LIMIT):
        chunk = stores[first:first + QUERY_LIMIT]
        queries = [{
            "Id": f"s{i}",
            "MetricStat": {
                "Metric": {"Namespace": event["namespace"], "MetricName": event["metric_name"],
                           "Dimensions": [{"Name": "Store", "Value": store}]},
                "Period": DAY,
                "Stat": "Sum",
            },
        } for i, store in enumerate(chunk)]
        # One request reads every store's metric; results can span pages.
        pages = cloudwatch.get_paginator("get_metric_data").paginate(MetricDataQueries=queries, StartTime=start, EndTime=end)
        for page in pages:
            for result in page["MetricDataResults"]:
                totals[chunk[int(result["Id"][1:])]] += sum(result["Values"])
    return {"totals": totals}
