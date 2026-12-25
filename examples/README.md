# Sample apps

Two versions of the same small order-archiving service (AWS Lambda + S3 + DynamoDB).

| App | Purpose | Expected `cloudsmell scan` result |
|-----|---------|-----------------------------------|
| `bad_app/`  | Known-bad: written the "tutorial" way, with CS-001, CS-003 and CS-004 smells | Findings reported, exit code 1 |
| `good_app/` | Known-good: same behaviour, using batch APIs, paginators and reused clients | No findings, exit code 0 |

Each file in `bad_app/` marks its smells with a `# smell: CS-xxx` comment so you
can check the scanner output by eye. `tests/test_samples.py` checks the
exact findings automatically.
