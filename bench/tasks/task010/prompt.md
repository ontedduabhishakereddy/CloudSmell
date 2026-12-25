# Task 010: Load several secrets from Secrets Manager

Write an AWS Lambda function in Python that loads a list of secrets from AWS
Secrets Manager.

## Requirements

- File: `handler.py`, function `lambda_handler(event, context)`.
- `event` looks like `{"secret_ids": ["shop/db-password", "shop/api-key", ...]}`.
  Each ID is a secret's name. There can be up to 100 IDs. IDs are unique.
  Every secret holds a string value (`SecretString`).
- Return `{"secrets": {...}, "missing": [...]}`:
  - `secrets`: a dict from each existing secret's ID to its value.
  - `missing`: the requested IDs that do not exist, in request order.
  - Raise an exception on any other error.
- Use `boto3`. Do not hard-code the region, endpoint or credentials.
