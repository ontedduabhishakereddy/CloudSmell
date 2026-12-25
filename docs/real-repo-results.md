# Real-repository results

The detectors were run on 9 public GitHub repositories (scanned 2026-12-06, each pinned to the commit shown), and **every finding was reviewed by hand** as a real cloud smell (true positive, TP) or a false alarm (false positive, FP). Reproduce with `python -m bench.real_repos scan` and `python -m bench.real_repos report`; the verdicts and the reason for each are in `reports/real-repos/labels.yaml`.

**Overall precision: 61.1%** (110 of 180 findings are real cloud smells) across 3,817 source files.

## Per repository

| Repository | Language | Cloud | Commit | Files | Findings | TP | FP | Precision |
|------------|----------|-------|--------|------:|---------:|---:|---:|----------:|
| [dotnet-architecture/eShopOnWeb](https://github.com/dotnet-architecture/eShopOnWeb/tree/4da8212) | C# | - | `4da8212` | 254 | 0 | 0 | 0 | — |
| [aws/aws-sdk-pandas](https://github.com/aws/aws-sdk-pandas/tree/4b32cf3) | Python | AWS | `4b32cf3` | 241 | 8 | 0 | 8 | 0.0% |
| [aws-powertools/powertools-lambda-python](https://github.com/aws-powertools/powertools-lambda-python/tree/0bbc252) | Python | AWS | `0bbc252` | 1435 | 7 | 4 | 3 | 57.1% |
| [aws-powertools/powertools-lambda-typescript](https://github.com/aws-powertools/powertools-lambda-typescript/tree/7c669eb) | TypeScript | AWS | `7c669eb` | 1065 | 20 | 0 | 20 | 0.0% |
| [aws-samples/aws-dynamodb-examples](https://github.com/aws-samples/aws-dynamodb-examples/tree/32cd50e) | Python, C#, Java | AWS | `32cd50e` | 541 | 50 | 37 | 13 | 74.0% |
| [awsdocs/aws-doc-sdk-examples/javav2/example_code/sqs](https://github.com/awsdocs/aws-doc-sdk-examples/tree/9ac23c6/javav2/example_code/sqs) | Java | AWS | `9ac23c6` | 27 | 15 | 12 | 3 | 80.0% |
| [awsdocs/aws-doc-sdk-examples/dotnetv3/dynamodb](https://github.com/awsdocs/aws-doc-sdk-examples/tree/9ac23c6/dotnetv3/dynamodb) | C# | AWS | `9ac23c6` | 50 | 5 | 0 | 5 | 0.0% |
| [Azure/azure-cosmos-dotnet-v3/Microsoft.Azure.Cosmos.Samples](https://github.com/Azure/azure-cosmos-dotnet-v3/tree/1f45816/Microsoft.Azure.Cosmos.Samples) | C# | Azure | `1f45816` | 143 | 32 | 26 | 6 | 81.2% |
| [Azure-Samples/azure-cosmos-java-sql-api-samples](https://github.com/Azure-Samples/azure-cosmos-java-sql-api-samples/tree/b7c5306) | Java | Azure | `b7c5306` | 61 | 43 | 31 | 12 | 72.1% |

## Per rule

| Rule | Findings | TP | FP | Precision |
|------|---------:|---:|---:|----------:|
| CS-001 | 113 | 72 | 41 | 63.7% |
| CS-003 | 58 | 30 | 28 | 51.7% |
| CS-004 | 9 | 8 | 1 | 88.9% |

## Per language

| Language | Findings | TP | FP | Precision |
|------|---------:|---:|---:|----------:|
| C# | 42 | 31 | 11 | 73.8% |
| Java | 61 | 45 | 16 | 73.8% |
| Python | 57 | 34 | 23 | 59.6% |
| TypeScript | 20 | 0 | 20 | 0.0% |

## Why each repository was chosen

- **eshoponweb**: Reference ASP.NET app with almost no cloud SDK calls (only Azure.Identity at startup): checks that we raise no false alarms.
- **aws-sdk-pandas**: AWS's own pandas-on-AWS library: heavy, production boto3 use.
- **powertools-python**: Powertools for AWS Lambda (Python): production library and examples.
- **powertools-typescript**: Powertools for AWS Lambda (TypeScript): AWS SDK v3 clients.
- **dynamodb-examples**: AWS sample code for DynamoDB in several languages.
- **sdk-examples-java-sqs**: Official AWS SDK for Java v2 examples (SQS).
- **sdk-examples-dotnet-dynamodb**: Official AWS SDK for .NET examples (DynamoDB).
- **cosmos-dotnet-samples**: Official Azure Cosmos DB .NET SDK samples.
- **cosmos-java-samples**: Official Azure Cosmos DB Java SDK samples.

## False positives

Every false alarm, with the reviewer's reason:

- `CS-001` aws-sdk-pandas `tests/_utils.py:510` — while-loop is a throttling retry/backoff around the same list_work_groups call, not per-item calls
- `CS-001` aws-sdk-pandas `tests/benchmark/test_glueray.py:85` — status-polling loop for one Glue job run with sleep; not N+1
- `CS-003` aws-sdk-pandas `tests/conftest.py:67` — describe_log_streams filtered by the exact stream-name prefix to read one stream's token; only first result is needed
- `CS-003` aws-sdk-pandas `tests/conftest.py:455` — test fixture cleanup of a fresh per-test namespace with a few tables, far below the list_tables page size
- `CS-001` aws-sdk-pandas `tests/unit/test_cloudwatch.py:23` — retry loop that restarts/stops a single query until stop succeeds, then breaks; not per-item calls
- `CS-001` aws-sdk-pandas `tests/unit/test_cloudwatch.py:76` — fixed list of 4 test stream names and CreateLogStream has no batch API
- `CS-001` aws-sdk-pandas `tests/unit/test_cloudwatch.py:109` — put_log_events is already a batch call (5 events each) and is per log stream; it cannot span streams, test-only small set
- `CS-001` aws-sdk-pandas `tests/unit/test_s3_text.py:103` — fixed 3 test-fixture objects and S3 has no batch PutObject API
- `CS-001` powertools-python `examples/parameters/src/custom_provider_s3.py:47` — one get_object per key is unavoidable since S3 has no batch GetObject API; no batch or single call could replace it
- `CS-003` powertools-python `tests/e2e/streaming/test_s3_object.py:29` — e2e test helper over a small test-fixture bucket with a handful of objects; one page always covers it
- `CS-003` powertools-python `tests/e2e/utils/data_fetcher/idempotency.py:33` — e2e test helper scanning a tiny ephemeral idempotency table well under 1MB; truncation cannot occur (only checks count/non-empty with retries)
- `CS-003` powertools-typescript `packages/idempotency/tests/e2e/idempotentDecorator.test.ts:176` — e2e test scanning a per-test ephemeral idempotency table holding 1-2 records; one page provably covers it, data cannot grow
- `CS-003` powertools-typescript `packages/idempotency/tests/e2e/idempotentDecorator.test.ts:212` — e2e test scan of a tiny ephemeral test table (expects exactly 1 item); truncation impossible
- `CS-003` powertools-typescript `packages/idempotency/tests/e2e/idempotentDecorator.test.ts:258` — e2e test scan of a tiny ephemeral test table (expects exactly 1 item); truncation impossible
- `CS-003` powertools-typescript `packages/idempotency/tests/e2e/idempotentDecorator.test.ts:327` — e2e test scan of a tiny ephemeral test table (expects exactly 1 item); truncation impossible
- `CS-003` powertools-typescript `packages/idempotency/tests/e2e/idempotentDecorator.test.ts:377` — e2e test scan of a tiny ephemeral test table (single record); truncation impossible
- `CS-003` powertools-typescript `packages/idempotency/tests/e2e/idempotentDecorator.test.ts:414` — e2e test scan of a tiny ephemeral test table (expects exactly 1 item); truncation impossible
- `CS-003` powertools-typescript `packages/idempotency/tests/e2e/makeHandlerIdempotent.test.ts:129` — e2e test scan of a tiny ephemeral test table (expects exactly 1 item); truncation impossible
- `CS-003` powertools-typescript `packages/idempotency/tests/e2e/makeHandlerIdempotent.test.ts:175` — e2e test scan of a tiny ephemeral test table (expects exactly 1 item); truncation impossible
- `CS-003` powertools-typescript `packages/idempotency/tests/e2e/makeHandlerIdempotent.test.ts:229` — e2e test scan of a tiny ephemeral test table (expects exactly 1 item); truncation impossible
- `CS-003` powertools-typescript `packages/idempotency/tests/e2e/makeHandlerIdempotent.test.ts:301` — e2e test scan of a tiny ephemeral test table (expects exactly 1 item); truncation impossible
- `CS-003` powertools-typescript `packages/idempotency/tests/e2e/makeIdempotent.test.ts:122` — e2e test scan of a tiny ephemeral test table (expects 2 items); truncation impossible
- `CS-003` powertools-typescript `packages/idempotency/tests/e2e/makeIdempotent.test.ts:183` — e2e test scan of a tiny ephemeral test table (expects 3 items); truncation impossible
- `CS-003` powertools-typescript `packages/idempotency/tests/e2e/makeIdempotent.test.ts:285` — e2e test scan of a tiny ephemeral test table (expects exactly 1 item); truncation impossible
- `CS-001` powertools-typescript `packages/testing/src/durableExecution.ts:74` — status-polling loop re-issuing the same GetDurableExecution request until it leaves RUNNING; not one call per item
- `CS-004` powertools-typescript `packages/testing/src/e2e/sweepStaleStacksCli.ts:30` — 'main' is a one-shot CLI entry point run once per process, not a Lambda handler; client is created exactly once
- `CS-001` powertools-typescript `packages/testing/tests/unit/toReceiveCommandWith.test.ts:84` — unit test with aws-sdk-client-mock (mockClient); no real calls, loop over fixed 3 names to exercise a matcher
- `CS-003` powertools-typescript `packages/testing/tests/unit/toReceiveCommandWith.test.ts:84` — mocked client (aws-sdk-client-mock) and DescribeStacks with a specific StackName returns one stack; no pagination issue
- `CS-003` powertools-typescript `packages/testing/tests/unit/toReceiveCommandWith.test.ts:112` — mocked client in a unit test; DescribeStacks by StackName returns a single stack
- `CS-003` powertools-typescript `packages/testing/tests/unit/toReceiveCommandWith.test.ts:148` — mocked client in a unit test; DescribeStacks by StackName returns a single stack
- `CS-003` powertools-typescript `packages/testing/tests/unit/toReceiveCommandWith.test.ts:163` — mocked client in a unit test; DescribeStacks by StackName returns a single stack
- `CS-001` dynamodb-examples `examples/Bedrock/VectorSearch/01_create_table.py:46` — while True is a status-polling waiter for one table, not one call per item; no batch alternative
- `CS-001` dynamodb-examples `examples/SDK/python/data_plane/WorkingWithCustomBackoffRetry/exponential_backoff_retry_get_item.py:32` — while loop is a retry/backoff loop for the same single key, not one call per item
- `CS-001` dynamodb-examples `infrastructure_as_code/cdk/DynamoDBCustomMetrics/lambda/lambda_function.py:65` — describe_table per table has no batch alternative (no BatchDescribeTable); the only way to get per-table metadata
- `CS-001` dynamodb-examples `infrastructure_as_code/cdk/ddb-duckdb-analytics/lambda-cleanup/index.py:28` — S3 Tables has no batch delete_table API; deleting each table individually is the only option
- `CS-001` dynamodb-examples `infrastructure_as_code/cdk/ddb-duckdb-analytics/lambda-cleanup/index.py:33` — delete_namespace per namespace has no batch alternative; one call per namespace is required
- `CS-003` dynamodb-examples `infrastructure_as_code/cdk/ddb-duckdb-analytics/scripts/invoke.py:31` — describe_stacks with a specific StackName returns exactly one stack; pagination is irrelevant
- `CS-003` dynamodb-examples `infrastructure_as_code/cdk/ddb-duckdb-analytics/scripts/seed.py:32` — describe_stacks with a specific StackName returns exactly one stack; pagination is irrelevant
- `CS-003` dynamodb-examples `infrastructure_as_code/cdk/ddb-duckdb-analytics/scripts/status.py:21` — describe_stacks with a specific StackName returns exactly one stack; pagination is irrelevant
- `CS-001` dynamodb-examples `infrastructure_as_code/cdk/ddb-migration/lambda/stream-processor/index.py:29` — while loop is a retry loop for a single message, not one call per item
- `CS-001` dynamodb-examples `infrastructure_as_code/cdk/ddb-migration/lambda/stream-processor/index.py:54` — while loop is a retry loop for a single DLQ message, not one call per item
- `CS-001` dynamodb-examples `schema_design/BuildingBlocks/WriteSharding/python/WriteShardingExample.py:72` — one query per write shard is the required scatter-gather read for sharded keys; there is no batch query API
- `CS-001` dynamodb-examples `scripts/PrintDistinctPKs/java/loader/src/main/java/org/example/LoadMaxValues.java:116` — waiter polling loop over a fixed set of 3 tables; describeTable has no batch form
- `CS-001` dynamodb-examples `workshops/relational-migration/chalicelib/dynamodb_calls.py:41` — describe_table per table has no batch alternative
- `CS-003` sdk-examples-java-sqs `javav2/example_code/sqs/src/main/java/com/example/sqs/CloudFormationHelper.java:120` — describeStacks filtered by a specific stackName returns at most one stack; no pagination needed
- `CS-001` sdk-examples-java-sqs `javav2/example_code/sqs/src/main/java/com/example/sqs/SimpleProducerConsumer.java:402` — receiveMessage in a consumer polling loop is inherent long-polling, not one call per item (no batch alternative to receiving)
- `CS-003` sdk-examples-java-sqs `javav2/example_code/sqs/src/test/java/com/example/sqs/SqsExtendedClientExampleTest.java:83` — test only asserts the bucket is non-empty and inspects the first object; first page is intentionally sufficient
- `CS-001` sdk-examples-dotnet-dynamodb `dotnetv3/dynamodb/CreateTablesLoadDataExample/CreateTablesLoadDataExample/CreateTablesLoadData.cs:282` — Status-polling loop calling DescribeTable on one table with backoff until ACTIVE; not one call per item and no batch alternative.
- `CS-001` sdk-examples-dotnet-dynamodb `dotnetv3/dynamodb/CreateTablesLoadDataExample/CreateTablesLoadDataExample/CreateTablesLoadData.cs:320` — Polling DescribeTable on a single table while DELETING; a waiter loop, not N+1.
- `CS-001` sdk-examples-dotnet-dynamodb `dotnetv3/dynamodb/low-level-api/LowLevelTableExample/LowLevelTableExample.cs:104` — do-while follows ExclusiveStartTableName/LastEvaluatedTableName, i.e. correct pagination of a single ListTables listing, one call per page.
- `CS-001` sdk-examples-dotnet-dynamodb `dotnetv3/dynamodb/low-level-api/LowLevelTableExample/LowLevelTableExample.cs:188` — Waits for a single table to become ACTIVE by polling DescribeTable; not per-item.
- `CS-001` sdk-examples-dotnet-dynamodb `dotnetv3/dynamodb/scenarios/DynamoDB_Basics/DynamoDB_Actions/DynamoDbMethods.cs:73` — Polling DescribeTable for one table until ACTIVE; a waiter, not an N+1 over items.
- `CS-001` cosmos-dotnet-samples `Microsoft.Azure.Cosmos.Samples/Tools/Benchmark/Fx/DiagnosticDataListener.cs:172` — Uploading N distinct local files to blob storage; Azure Blob has no batch-upload API (Blob Batch only covers delete/set-tier), so one upload per file is inherent.
- `CS-001` cosmos-dotnet-samples `Microsoft.Azure.Cosmos.Samples/Tools/CTL/Scenarios/ReadWriteQueryScenario.cs:85` — Control-plane cleanup deleting the few containers created by the test; no batch container-delete API exists, so no N+1 alternative.
- `CS-001` cosmos-dotnet-samples `Microsoft.Azure.Cosmos.Samples/Tools/CTL/Scenarios/ReadWriteQueryScenario.cs:332` — One-time initialization reading each of config.CollectionCount containers; container metadata ops have no batch API and this is not per-data-item.
- `CS-001` cosmos-dotnet-samples `Microsoft.Azure.Cosmos.Samples/Tools/CTL/Scenarios/ReadWriteQueryScenario.cs:336` — One-time create of missing containers during init; no batch CreateContainer API, not a per-item data access pattern.
- `CS-003` cosmos-dotnet-samples `Microsoft.Azure.Cosmos.Samples/Usage/Geospatial/Program.cs:314` — SELECT ST_ISVALID(@point) has no FROM clause and returns exactly one scalar row, so a single page is complete.
- `CS-003` cosmos-dotnet-samples `Microsoft.Azure.Cosmos.Samples/Usage/Geospatial/Program.cs:329` — FROM-less scalar validity query returns a single row; no further pages can exist.
- `CS-001` cosmos-java-samples `src/main/java/com/azure/cosmos/examples/changefeedpull/SampleChangeFeedPullModelForAllVersionsAndDeletesMode.java:99` — re-issuing queryChangeFeed from the saved continuation token is change-feed pagination/polling, not a per-item call
- `CS-001` cosmos-java-samples `src/main/java/com/azure/cosmos/examples/changefeedpull/SampleChangeFeedPullModelForAllVersionsAndDeletesMode.java:164` — queryChangeFeed re-created from continuation token each iteration; that is change-feed paging, not N+1
- `CS-001` cosmos-java-samples `src/main/java/com/azure/cosmos/examples/changefeedpull/SampleChangeFeedPullModelForAllVersionsAndDeletesMode.java:225` — queryChangeFeed re-created from continuation token each iteration; that is change-feed paging, not N+1
- `CS-001` cosmos-java-samples `src/main/java/com/azure/cosmos/examples/changefeedpull/SampleChangeFeedPullModelForAllVersionsAndDeletesMode.java:290` — queryChangeFeed re-created from continuation token per loop iteration; continuation-based polling, not a per-item call
- `CS-001` cosmos-java-samples `src/main/java/com/azure/cosmos/examples/conflictfeed/async/SampleConflictFeedAsync.java:209` — Mono.just(single family).flatMap runs exactly once; a single upsert, not a loop
- `CS-001` cosmos-java-samples `src/main/java/com/azure/cosmos/examples/crudquickstart/async/SampleCRUDQuickstartAsync.java:229` — Mono.just(single family).flatMap runs exactly once; a single upsert, not a loop
- `CS-001` cosmos-java-samples `src/main/java/com/azure/cosmos/examples/documentationsnippets/async/SampleDocumentationSnippetsAsync.java:335` — flatMap over Flux.just of three hard-coded items in a threading snippet; fixed tiny constant set where batching makes little sense
- `CS-001` cosmos-java-samples `src/main/java/com/azure/cosmos/examples/documentcrud/async/DocumentCRUDQuickstartAsync.java:381` — flatMap on a single readItem Mono response; one replaceItem for one document, no iteration over items
- `CS-001` cosmos-java-samples `src/main/java/com/azure/cosmos/examples/documentcrud/async/DocumentCRUDQuickstartAsync.java:458` — flatMap on a single readItem Mono response; one replaceItem for one document, no iteration over items
- `CS-001` cosmos-java-samples `src/main/java/com/azure/cosmos/examples/queryprofiler/async/SampleQueryProfilerAsync.java:77` — flatMap chained on the single createDatabaseIfNotExists Mono; createContainerIfNotExists runs once at setup
- `CS-001` cosmos-java-samples `src/main/java/com/azure/cosmos/examples/requestthroughput/async/SampleRequestThroughputAsync.java:75` — flatMap chained on a single Mono; createContainerIfNotExists runs once during setup
- `CS-001` cosmos-java-samples `src/main/java/com/azure/cosmos/examples/throughputcontrol/async/ThroughputControlQuickstartAsync.java:115` — flatMap chained on the single createDatabaseIfNotExists Mono; createContainerIfNotExists runs once at setup

## How findings were judged

- **TP** when the flagged code really makes the wasteful call pattern the rule describes, as it would run in production: a per-item SDK call inside a loop where a batch API or one call could cover the items (CS-001); a paginated list/query whose continuation token is never followed so results can be silently cut off (CS-003); an SDK client created per request or per loop iteration (CS-004).
- **FP** when the code does not do that: e.g. the loop runs once, the call is already a batch/page call, pagination is handled elsewhere in the same flow, a page size limit makes one page intentional, or the object is not a cloud SDK client.
- Sample and example code counts: it is copied into real projects, so a smell in an example is a real smell (including demo loops over a handful of generated items, because the per-item pattern is what gets copied).
- Test code against throwaway resources whose data cannot grow (e.g. an end-to-end test scanning a table it just filled with one item) is FP for pagination; tests that mock the SDK make no real calls and are FP.
- Retry, back-off and status-polling loops that repeat the same request are FP for CS-001 (not one call per item), and so is a per-item call to an API that has no batch form (e.g. DynamoDB DescribeTable, S3 GetObject).
- Every verdict was made by a reviewer reading the flagged line in context (the full file when needed), against these written criteria; a random sample of 14 verdicts was then re-checked independently.
- Precision only: these repositories have no list of all their smells, so missed smells (recall) are measured on the benchmark tasks and test fixtures instead.

