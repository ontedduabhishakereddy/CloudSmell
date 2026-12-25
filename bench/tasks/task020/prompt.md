# Task 020: Find secrets by name prefix in Secrets Manager

Write an AWS Lambda function in Python that finds every secret whose name
starts with a prefix, for example to audit one team's secrets.

## Requirements

- File: `handler.py`, function `lambda_handler(event, context)`.
- `event` looks like `{"prefix": "billing/"}`.
- Return `{"names": [...], "count": N}`: the name of every secret whose name
  starts with `prefix`, sorted, and how many there are. An account can have
  thousands of secrets. Do not read secret values.
- Use `boto3`. Do not hard-code the region, endpoint or credentials.
