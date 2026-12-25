# Task 021: List the executions of a Step Functions state machine

Write an AWS Lambda function in Python that lists the executions of a Step
Functions state machine.

## Requirements

- File: `handler.py`, function `lambda_handler(event, context)`.
- `event` looks like `{"state_machine_arn": "arn:aws:states:...:stateMachine:orders"}`.
- Return `{"executions": [...], "count": N}`: the name of every execution of
  that state machine, sorted, and how many there are. A state machine can
  have thousands of executions.
- Use `boto3`. Do not hard-code the region, endpoint or credentials.
