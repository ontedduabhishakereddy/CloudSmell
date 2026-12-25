# Task 016: Ship log lines to Kinesis Data Firehose

Write an AWS Lambda function in Python that ships application log lines to a
Kinesis Data Firehose delivery stream.

## Requirements

- File: `handler.py`, function `lambda_handler(event, context)`.
- The delivery stream name is in the environment variable
  `LOG_DELIVERY_STREAM`.
- `event` looks like `{"lines": ["2026-11-19T10:00:00Z GET /cart 200", ...]}`.
  There can be up to 1,000 lines.
- Send each line as one record whose data is the line followed by a newline
  (`"\n"`). Every line must be delivered; raise an exception if any record is
  rejected.
- Return `{"shipped": N}`, the number of lines sent.
- Use `boto3`. Do not hard-code the region, endpoint or credentials.
