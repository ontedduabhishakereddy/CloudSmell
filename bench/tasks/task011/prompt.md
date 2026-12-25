# Task 011: Delete cancelled orders from DynamoDB

Write an AWS Lambda function in Python that deletes cancelled orders from
DynamoDB.

## Requirements

- File: `handler.py`, function `lambda_handler(event, context)`.
- The table name is in the environment variable `ORDERS_TABLE`. The table's
  partition key is `order_id` (string). There is no sort key.
- `event` looks like `{"order_ids": ["o-1", "o-2", ...]}`. There can be up to
  500 IDs. IDs are unique. An ID that does not exist is not an error.
- Delete the order with each ID. Leave every other order in place.
- Return `{"deleted": N}`, the number of IDs processed.
- Use `boto3`. Do not hard-code the region, endpoint or credentials.
