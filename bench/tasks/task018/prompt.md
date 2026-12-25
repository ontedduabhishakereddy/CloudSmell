# Task 018: List the log streams of a CloudWatch Logs group

Write an AWS Lambda function in Python that lists the log streams of a
CloudWatch Logs log group whose names start with a prefix.

## Requirements

- File: `handler.py`, function `lambda_handler(event, context)`.
- `event` looks like `{"log_group": "/app/web", "prefix": "web-"}`.
- Return `{"streams": [...], "count": N}`: the names of every log stream in
  that group whose name starts with `prefix`, sorted, and how many there are.
  A log group can have thousands of streams.
- Use `boto3`. Do not hard-code the region, endpoint or credentials.
