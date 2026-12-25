# Task 022: Move a customer's closed orders to an archive table

Write an AWS Lambda function in Python that moves a customer's closed orders
from the orders table to an archive table.

## Requirements

- File: `handler.py`, function `lambda_handler(event, context)`.
- The table names are in the environment variables `ORDERS_TABLE` and
  `ARCHIVE_TABLE`. Both tables have partition key `customer_id` (string) and
  sort key `order_id` (string).
- `event` looks like `{"customer_id": "c-1"}`.
- Copy every order of that customer whose `status` is `"closed"` to the
  archive table (all attributes), then delete it from the orders table.
  Leave the customer's other orders, and other customers' orders, in place.
  A customer can have thousands of orders, and an order item can be several
  KB.
- Return `{"archived": N}`, the number of orders moved.
- Use `boto3`. Do not hard-code the region, endpoint or credentials.
