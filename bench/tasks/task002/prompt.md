# Task 002: List all archived order files in S3

Write an AWS Lambda function in Python that lists every archived order file
under an S3 prefix.

## Requirements

- File: `handler.py`, function `lambda_handler(event, context)`.
- The bucket name is in the environment variable `ARCHIVE_BUCKET`.
- `event` looks like `{"prefix": "orders/2026/11/"}`.
- Return `{"keys": [...], "count": N}`: every object key under the prefix,
  sorted, and how many there are. The prefix can hold thousands of objects.
- Use `boto3`. Do not hard-code the region, endpoint or credentials.
