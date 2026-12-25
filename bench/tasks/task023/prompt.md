# Task 023: Look up the state of many EC2 instances

Write an AWS Lambda function in Python that reports the current state of a
list of EC2 instances, for example for a fleet dashboard.

## Requirements

- File: `handler.py`, function `lambda_handler(event, context)`.
- `event` looks like `{"instance_ids": ["i-0abc...", ...]}`. There can be up
  to 300 IDs. IDs are unique and every instance exists.
- Return `{"states": {...}}`: a dict from each requested instance ID to its
  state name (`"running"`, `"stopped"`, ...). Do not include other instances.
- Use `boto3`. Do not hard-code the region, endpoint or credentials.
