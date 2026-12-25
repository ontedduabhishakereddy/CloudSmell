# Task 025: Delete retired parameters from SSM Parameter Store

Write an AWS Lambda function in Python that deletes configuration parameters
that are no longer used.

## Requirements

- File: `handler.py`, function `lambda_handler(event, context)`.
- `event` looks like `{"names": ["/shop/prod/old_flag", ...]}`: full parameter
  names. There can be up to 100 names. Names are unique.
- Delete each parameter. A name that does not exist is not an error, but is
  reported.
- Return `{"deleted": [...], "missing": [...]}`: the names that were deleted
  and the names that did not exist, each in request order.
- Use `boto3`. Do not hard-code the region, endpoint or credentials.
