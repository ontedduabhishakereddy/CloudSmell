# Task 003: Forward orders to an SQS queue

Write an AWS Lambda function in Python that sends incoming orders to an SQS
queue for downstream processing.

## Requirements

- File: `handler.py`, function `lambda_handler(event, context)`.
- The queue URL is in the environment variable `ORDERS_QUEUE_URL`.
- `event` looks like `{"orders": [{"order_id": "o-1", ...}, ...]}`. There can
  be up to 200 orders. Order IDs are unique.
- Send each order as one SQS message whose body is the order serialized as
  JSON. Every order must be delivered; raise an exception if any message
  cannot be sent.
- Return `{"sent": N}`, the number of orders sent.
- Use `boto3`. Do not hard-code the region, endpoint or credentials.
