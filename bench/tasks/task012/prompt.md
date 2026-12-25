# Task 012: Find orders by status with a DynamoDB index

Write an AWS Lambda function in Python that finds every order with a given
status, using the table's global secondary index.

## Requirements

- File: `handler.py`, function `lambda_handler(event, context)`.
- The table name is in the environment variable `ORDERS_TABLE`. The table's
  partition key is `order_id` (string). Its global secondary index
  `status-index` has partition key `status` (string) and sort key
  `created_at` (string, ISO 8601) and projects all attributes.
- `event` looks like `{"status": "pending"}`.
- Return `{"order_ids": [...], "count": N}`: the IDs of every order with that
  status, oldest `created_at` first, and how many there are. There can be
  thousands of matching orders, and an order item can be several KB.
- Use `boto3`. Do not hard-code the region, endpoint or credentials.
