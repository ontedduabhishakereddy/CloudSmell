# Task 013: Total size of a customer's files in S3

Write an AWS Lambda function in Python that reports how much storage one
customer uses.

## Requirements

- File: `handler.py`, function `lambda_handler(event, context)`.
- The bucket name is in the environment variable `DATA_BUCKET`. A customer's
  files are stored under the prefix `customers/<customer_id>/`.
- `event` looks like `{"customer_id": "c-42"}`.
- Return `{"files": N, "bytes": B}`: how many objects are under that
  customer's prefix and their total size in bytes. A customer can have
  thousands of files.
- Use `boto3`. Do not hard-code the region, endpoint or credentials.
