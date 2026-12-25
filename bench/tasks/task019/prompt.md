# Task 019: Load named feature flags from SSM Parameter Store

Write an AWS Lambda function in Python that loads a list of feature flags
stored as SSM parameters.

## Requirements

- File: `handler.py`, function `lambda_handler(event, context)`.
- `event` looks like `{"names": ["/flags/checkout_v2", "/flags/new_search", ...]}`:
  full parameter names. There can be up to 50 names. Names are unique.
- Return `{"flags": {...}, "missing": [...]}`:
  - `flags`: a dict from each existing parameter's name to its value.
  - `missing`: the requested names that do not exist, in request order.
- Use `boto3`. Do not hard-code the region, endpoint or credentials.
