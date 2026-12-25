# Task 017: Write audit events to CloudWatch Logs

Write an AWS Lambda function in Python that writes audit events to
CloudWatch Logs.

## Requirements

- File: `handler.py`, function `lambda_handler(event, context)`.
- The log group name is in the environment variable `AUDIT_LOG_GROUP`. The
  log group exists.
- `event` looks like
  `{"stream": "deploys-2026-11-19", "events": [{"timestamp": 1763546400000, "message": "..."}, ...]}`.
  `timestamp` is in milliseconds since the epoch. There can be up to 1,000
  events, in any order, all from the last 24 hours.
- Write every event to the log stream named `stream` in that log group,
  creating the stream if it does not exist. If there are no events, do
  nothing.
- Return `{"written": N}`, the number of events written.
- Use `boto3`. Do not hard-code the region, endpoint or credentials.
