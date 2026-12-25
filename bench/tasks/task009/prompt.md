# Task 009: Load app configuration from SSM Parameter Store

Write an AWS Lambda function in Python that loads an application's
configuration from SSM Parameter Store.

## Requirements

- File: `handler.py`, function `lambda_handler(event, context)`.
- `event` looks like `{"path": "/shop/prod"}`. The configuration is every
  parameter under that path, at any depth.
- Return `{"config": {...}}`: a dict from each parameter's name relative to
  the path (without the leading slash) to its value. For example
  `/shop/prod/db/host` becomes the key `"db/host"`. `SecureString` values
  are returned decrypted. A path can hold hundreds of parameters.
- Use `boto3`. Do not hard-code the region, endpoint or credentials.
