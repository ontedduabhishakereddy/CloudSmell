# Task 005: Get all orders of a customer from DynamoDB

Write an AWS Lambda function in Python that returns every order of one
customer.

## Requirements

- File: `handler.py`, function `lambda_handler(event, context)`.
- The table name is in the environment variable `ORDERS_TABLE`. The table's
  partition key is `customer_id` (string) and its sort key is `order_id`
  (string).
- `event` looks like `{"customer_id": "c-1"}`.
- Return `{"orders": [...], "count": N}`: every order of that customer, sorted
  by `order_id`, and how many there are. Each order is a dict of its
  attributes (all attributes are strings). A customer can have thousands of
  orders, and an order item can be several KB.
- Use `boto3`. Do not hard-code the region, endpoint or credentials.
