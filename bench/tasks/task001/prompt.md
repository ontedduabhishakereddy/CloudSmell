# Task 001: Load a batch of orders from DynamoDB

Write an AWS Lambda function in Python that loads several orders from DynamoDB
by their IDs.

## Requirements

- File: `handler.py`, function `lambda_handler(event, context)`.
- The table name is in the environment variable `ORDERS_TABLE`. The table's
  partition key is `order_id` (string). There is no sort key.
- `event` looks like `{"order_ids": ["o-1", "o-2", ...]}`. IDs are unique.
  There can be up to 500 IDs.
- Return:
  ```json
  {"orders": [...], "missing": [...]}
  ```
  - `orders`: the order items that exist, in the same order as `order_ids`.
    Each item is a dict of its attributes (all attributes are strings).
  - `missing`: the requested IDs that do not exist, in request order.
- Use `boto3`. Do not hard-code the region, endpoint or credentials.
