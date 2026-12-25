# Task 006: Delete a closed customer's files from S3

Write an AWS Lambda function in Python that deletes every file stored for a
customer whose account was closed.

## Requirements

- File: `handler.py`, function `lambda_handler(event, context)`.
- The bucket name is in the environment variable `DATA_BUCKET`. A customer's
  files are stored under the prefix `customers/<customer_id>/`, for example
  `customers/c-42/invoices/2026-11.pdf`.
- `event` looks like `{"customer_id": "c-42"}`.
- Delete every object under that customer's prefix and nothing else. A
  customer can have thousands of files. Raise an exception if any object
  cannot be deleted.
- Return `{"deleted": N}`, the number of objects deleted.
- Use `boto3`. Do not hard-code the region, endpoint or credentials.
