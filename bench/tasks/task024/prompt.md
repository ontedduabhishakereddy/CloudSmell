# Task 024: Daily totals of a CloudWatch metric for many stores

Write an AWS Lambda function in Python that reads the last 24 hours' total of
a CloudWatch metric for each of many stores, for a daily sales report.

## Requirements

- File: `handler.py`, function `lambda_handler(event, context)`.
- `event` looks like
  `{"namespace": "Shop", "metric_name": "OrderValue", "stores": ["s-001", "s-002", ...]}`.
  Each store's metric has one dimension, `Store`, whose value is the store
  ID. There can be up to 200 stores. Store IDs are unique.
- Return `{"totals": {...}}`: a dict from each store ID to the sum of its
  metric over the 24 hours up to now, as a float; `0.0` for a store with no
  data.
- Use `boto3`. Do not hard-code the region, endpoint or credentials.
