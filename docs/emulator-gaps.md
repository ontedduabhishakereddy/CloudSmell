# Emulator gaps: where LocalStack and moto differ from real AWS

The implementation guide (section 10, "Emulator ≠ real AWS") asks us to
document the gaps and to use the oracle for **relative** before/after call
counts, not absolute dollars. This page lists the gaps that matter for the
benchmark tasks and what we do about each.

Status: all task numbers in the README were measured on **moto 5.2.5**. The
LocalStack setup (`localstack/localstack:2026.10.7`, one compose file per task)
is in place but has not been run yet, because it needs a `LOCALSTACK_AUTH_TOKEN`.

## What the emulator is trusted for

- **API call counts.** Calls are counted in the SDK (botocore), before the
  request leaves the process, so the count is the same whichever emulator (or
  real AWS) answers. Retries happen below the counter and are not counted.
- **Functional behaviour** of the operations the tasks use: reads, writes,
  batch APIs, pagination tokens.

## Known gaps and how we handle them

| Gap | Real AWS | Emulator | Handling |
|-----|----------|----------|----------|
| Batch result order | DynamoDB BatchGetItem returns items in any order | moto returns request order | Task 001 tests reverse the results, so a solution that skips re-ordering fails |
| S3 DeleteObjects limit | Max 1,000 keys per request | moto accepts any number | Task 006 tests reject more than 1,000 keys |
| Kinesis partial failures | PutRecords can reject single records (throttled shard) | moto never rejects | Task 008 tests reject the last record of every multi-record request, deterministically |
| Secrets Manager batch limit | BatchGetSecretValue max 20 IDs | moto accepts any number | Task 010 tests reject more than 20 IDs |
| CloudWatch PutMetricData limit | Max 1,000 metrics / 1 MB per request | moto accepts any number | Not used by a task; noted only |
| CloudWatch GetMetricData limit | Max 500 queries per request | moto accepts any number | Task 024 tests reject more than 500 queries |
| CloudWatch GetMetricData namespace | Results are filtered by namespace | moto ignores the namespace (same metric name and dimensions in another namespace are summed in) | Task 024 tests use store IDs unique to each test |
| SQS DeleteMessageBatch limit | Max 10 entries per request | moto accepts any number | Task 014 tests reject more than 10 entries |
| Firehose PutRecordBatch limit | Max 500 records per request | moto accepts any number | Task 016 tests reject more than 500 records |
| Firehose buffering | Records are buffered (60 s+ or MBs) before landing in S3 | moto writes to S3 immediately | Task 016 tests read S3 right after the call; would need to wait on AWS |
| CloudWatch Logs PutLogEvents rules | Events in a request must be in chronological order; max 10,000 | moto accepts unsorted batches of any size | Task 017 tests reject both |
| Unpaginated listings | IAM list_users, Lambda list_functions, CloudWatch describe_alarms return pages | moto returns everything in one response | No pagination tasks use these APIs; EC2 describe_instances (task 023) tests per-item calls, not pagination |
| Page sizes | S3 list 1,000 keys; DynamoDB query/scan 1 MB (also on indexes); SSM by-path 10; SNS subscriptions 100; CloudWatch Logs streams 50; Secrets Manager 100; Step Functions executions 100 | moto matches these (checked) | Pagination tests rely on them (tasks 002, 005, 009, 012, 015, 018, 020, 021, 022) |
| SNS → SQS delivery | Asynchronous, at-least-once | moto delivers synchronously, exactly once | Tests read the queue right after the call; would need a short poll on AWS |
| Throttling and latency | Request rate limits, network latency | None | Call counts are compared, not timings; timing in reports is indicative only |
| IAM permissions | Enforced | Not enforced (any test credentials work) | Out of scope; tasks do not test permissions |
| Billing | Each request billed | Free | Oracle uses relative call counts only; no dollar figures (cost proxy is a later item) |
| Consistency | DynamoDB reads eventually consistent by default; SQS at-least-once | moto is immediately consistent | Tests do not depend on stale reads |

## What this means for results

- A **drop in call count** measured on the emulator is a real drop on AWS,
  because the SDK sends the same requests.
- **Passing tests** on the emulator is strong but not complete evidence. The
  gaps above that would hide real failures are enforced in the task tests.
  Delivery timing and throttling under load are not covered.
- **Timings** in reports reflect the local emulator, not AWS latency.
