# Task 015: List the email subscribers of an SNS topic

Write an AWS Lambda function in Python that lists everyone subscribed by
email to an SNS topic.

## Requirements

- File: `handler.py`, function `lambda_handler(event, context)`.
- `event` looks like `{"topic_arn": "arn:aws:sns:...:order-updates"}`.
- Return `{"emails": [...], "count": N}`: the endpoint (email address) of
  every subscription to that topic whose protocol is `email`, sorted, and how
  many there are. Ignore other protocols. A topic can have thousands of
  subscriptions.
- Use `boto3`. Do not hard-code the region, endpoint or credentials.
