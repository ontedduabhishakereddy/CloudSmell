# Task 004: Save a batch of orders to DynamoDB

Write an AWS Lambda function in Python that saves incoming orders to DynamoDB.

## Requirements

- File: `handler.py`, function `lambda_handler(event, context)`.
- The table name is in the environment variable `ORDERS_TABLE`. The table's
  partition key is `order_id` (string). There is no sort key.
- `event` looks like `{"orders": [{"order_id": "o-1", ...}, ...]}`. There can
  be up to 500 orders. Order IDs are unique. All attribute values are strings.
- Save every order as one item. An order that already exists is replaced.
- Return `{"saved": N}`, the number of orders saved.
- Use `boto3`. Do not hard-code the region, endpoint or credentials.
