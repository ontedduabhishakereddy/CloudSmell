# Task 014: Delete processed messages from an SQS queue

Write an AWS Lambda function in Python that removes messages a worker has
finished processing from an SQS queue.

## Requirements

- File: `handler.py`, function `lambda_handler(event, context)`.
- The queue URL is in the environment variable `ORDERS_QUEUE_URL`.
- `event` looks like `{"receipt_handles": ["AQEB...", ...]}`: the receipt
  handles of received messages. There can be up to 100. They are unique.
- Delete every one of those messages from the queue. Raise an exception if
  any message cannot be deleted.
- Return `{"deleted": N}`, the number of messages deleted.
- Use `boto3`. Do not hard-code the region, endpoint or credentials.
