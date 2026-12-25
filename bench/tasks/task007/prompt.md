# Task 007: Publish order status notifications to SNS

Write an AWS Lambda function in Python that publishes order status changes to
an SNS topic.

## Requirements

- File: `handler.py`, function `lambda_handler(event, context)`.
- The topic ARN is in the environment variable `ORDERS_TOPIC_ARN`.
- `event` looks like
  `{"notifications": [{"order_id": "o-1", "status": "shipped"}, ...]}`. There
  can be up to 100 notifications. Order IDs are unique.
- Publish each notification as one SNS message whose body is the
  notification serialized as JSON. Every notification must be published;
  raise an exception if any message cannot be published.
- Return `{"published": N}`, the number of notifications published.
- Use `boto3`. Do not hard-code the region, endpoint or credentials.
