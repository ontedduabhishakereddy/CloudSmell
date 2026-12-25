# Task 008: Stream click events to Kinesis

Write an AWS Lambda function in Python that forwards website click events to
a Kinesis data stream.

## Requirements

- File: `handler.py`, function `lambda_handler(event, context)`.
- The stream name is in the environment variable `CLICKS_STREAM`.
- `event` looks like
  `{"clicks": [{"click_id": "k-1", "user_id": "u-1", "page": "/home"}, ...]}`.
  There can be up to 1,000 clicks. Click IDs are unique.
- Send each click as one record: the data is the click serialized as JSON,
  and the partition key is the click's `user_id`.
- Kinesis can reject individual records of a request (for example when a
  shard is throttled). Every click must be delivered, so send rejected
  records again; raise an exception if a click still cannot be delivered.
- Return `{"sent": N}`, the number of clicks sent.
- Use `boto3`. Do not hard-code the region, endpoint or credentials.
