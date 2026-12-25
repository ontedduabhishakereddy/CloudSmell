"""Worked examples for the LLM fixer (few-shot prompting).

The model is not fine-tuned; it is taught inside the prompt. For each rule and
language there is one short, realistic file with the smell and the exact answer
we want back: SEARCH/REPLACE edits that fix the smell the way a senior engineer
would (respect the service's batch limits, handle partial failures, keep the
caller's behaviour and order, change nothing else).

Only CS-001 (N+1) examples are sent by default (EXAMPLE_RULES): measured on
the accuracy test set (docs/llm-accuracy.md), the model already fixes CS-003
and CS-004 correctly without examples, so their examples only cost tokens. They
are kept here (and tested) so they can be switched on for a weaker model.
Only the example for the file's language is sent: one example per request.

docs/llm-accuracy.md describes how the effect of these examples is measured.
"""

from __future__ import annotations

# (rule_id, language) -> (file excerpt with the smell, expected answer)
EXAMPLES: dict[tuple[str, str], tuple[str, str]] = {
    # ---------------- Python (boto3) ----------------
    ("CS-001", "python"): (
        '''import os
import boto3

TABLE_NAME = os.environ["ORDERS_TABLE"]
dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table(TABLE_NAME)


def load_orders(order_ids):
    orders = []
    for order_id in order_ids:
        item = table.get_item(Key={"order_id": order_id}).get("Item")
        if item:
            orders.append(item)
    return orders
''',
        '''<<<<<<< SEARCH
def load_orders(order_ids):
    orders = []
    for order_id in order_ids:
        item = table.get_item(Key={"order_id": order_id}).get("Item")
        if item:
            orders.append(item)
    return orders
=======
def load_orders(order_ids):
    found = {}
    for start in range(0, len(order_ids), 100):  # BatchGetItem takes at most 100 keys
        request = {TABLE_NAME: {"Keys": [{"order_id": i} for i in order_ids[start:start + 100]]}}
        while request:  # retry keys DynamoDB could not process this time
            resp = dynamodb.batch_get_item(RequestItems=request)
            for item in resp["Responses"].get(TABLE_NAME, []):
                found[item["order_id"]] = item
            request = resp.get("UnprocessedKeys")
    return [found[i] for i in order_ids if i in found]  # keep the caller's order
>>>>>>> REPLACE'''),
    ("CS-003", "python"): (
        '''import boto3

s3 = boto3.client("s3")


def list_reports(bucket, prefix):
    resp = s3.list_objects_v2(Bucket=bucket, Prefix=prefix)
    return [obj["Key"] for obj in resp.get("Contents", [])]
''',
        '''<<<<<<< SEARCH
    resp = s3.list_objects_v2(Bucket=bucket, Prefix=prefix)
    return [obj["Key"] for obj in resp.get("Contents", [])]
=======
    paginator = s3.get_paginator("list_objects_v2")  # a page holds at most 1,000 keys
    return [
        obj["Key"]
        for page in paginator.paginate(Bucket=bucket, Prefix=prefix)
        for obj in page.get("Contents", [])
    ]
>>>>>>> REPLACE'''),
    ("CS-004", "python"): (
        '''import json
import boto3


def lambda_handler(event, context):
    sqs = boto3.client("sqs")
    sqs.send_message(QueueUrl=event["queue_url"], MessageBody=json.dumps(event["order"]))
    return {"status": "queued"}
''',
        '''<<<<<<< SEARCH
import boto3


def lambda_handler(event, context):
    sqs = boto3.client("sqs")
=======
import boto3

sqs = boto3.client("sqs")  # created once per container and reused by warm invocations


def lambda_handler(event, context):
>>>>>>> REPLACE'''),

    # ---------------- TypeScript (AWS SDK v3) ----------------
    ("CS-001", "typescript"): (
        '''import { SQSClient, SendMessageCommand } from "@aws-sdk/client-sqs";

const sqs = new SQSClient({});

export async function publishOrders(queueUrl: string, orders: Order[]): Promise<void> {
  for (const order of orders) {
    await sqs.send(new SendMessageCommand({ QueueUrl: queueUrl, MessageBody: JSON.stringify(order) }));
  }
}
''',
        '''<<<<<<< SEARCH
import { SQSClient, SendMessageCommand } from "@aws-sdk/client-sqs";
=======
import { SQSClient, SendMessageBatchCommand } from "@aws-sdk/client-sqs";
>>>>>>> REPLACE
<<<<<<< SEARCH
  for (const order of orders) {
    await sqs.send(new SendMessageCommand({ QueueUrl: queueUrl, MessageBody: JSON.stringify(order) }));
  }
=======
  for (let start = 0; start < orders.length; start += 10) { // SendMessageBatch takes at most 10 entries
    const entries = orders.slice(start, start + 10).map((order, i) => ({
      Id: String(start + i),
      MessageBody: JSON.stringify(order),
    }));
    const result = await sqs.send(new SendMessageBatchCommand({ QueueUrl: queueUrl, Entries: entries }));
    if (result.Failed?.length) {
      throw new Error(`${result.Failed.length} message(s) were not sent: ${result.Failed.map((f) => f.Message).join("; ")}`);
    }
  }
>>>>>>> REPLACE'''),
    ("CS-003", "typescript"): (
        '''import { S3Client, ListObjectsV2Command } from "@aws-sdk/client-s3";

const s3 = new S3Client({});

export async function listReports(bucket: string, prefix: string): Promise<string[]> {
  const resp = await s3.send(new ListObjectsV2Command({ Bucket: bucket, Prefix: prefix }));
  return (resp.Contents ?? []).map((o) => o.Key!);
}
''',
        '''<<<<<<< SEARCH
import { S3Client, ListObjectsV2Command } from "@aws-sdk/client-s3";
=======
import { S3Client, paginateListObjectsV2 } from "@aws-sdk/client-s3";
>>>>>>> REPLACE
<<<<<<< SEARCH
  const resp = await s3.send(new ListObjectsV2Command({ Bucket: bucket, Prefix: prefix }));
  return (resp.Contents ?? []).map((o) => o.Key!);
=======
  const keys: string[] = [];
  for await (const page of paginateListObjectsV2({ client: s3 }, { Bucket: bucket, Prefix: prefix })) {
    keys.push(...(page.Contents ?? []).map((o) => o.Key!));
  }
  return keys;
>>>>>>> REPLACE'''),
    ("CS-004", "typescript"): (
        '''import { S3Client, PutObjectCommand } from "@aws-sdk/client-s3";

export const handler = async (event: { key: string; body: string }) => {
  const s3 = new S3Client({});
  await s3.send(new PutObjectCommand({ Bucket: process.env.BUCKET, Key: event.key, Body: event.body }));
};
''',
        '''<<<<<<< SEARCH
export const handler = async (event: { key: string; body: string }) => {
  const s3 = new S3Client({});
=======
const s3 = new S3Client({}); // created once per container and reused by warm invocations

export const handler = async (event: { key: string; body: string }) => {
>>>>>>> REPLACE'''),

    # ---------------- Java (AWS SDK for Java v2) ----------------
    ("CS-001", "java"): (
        '''import java.util.List;
import software.amazon.awssdk.services.sqs.SqsClient;
import software.amazon.awssdk.services.sqs.model.DeleteMessageRequest;
import software.amazon.awssdk.services.sqs.model.Message;

public class QueueCleaner {
    private final SqsClient sqs = SqsClient.create();

    public void deleteAll(String queueUrl, List<Message> messages) {
        for (Message m : messages) {
            sqs.deleteMessage(DeleteMessageRequest.builder()
                .queueUrl(queueUrl).receiptHandle(m.receiptHandle()).build());
        }
    }
}
''',
        '''<<<<<<< SEARCH
import software.amazon.awssdk.services.sqs.model.DeleteMessageRequest;
=======
import java.util.stream.Collectors;
import software.amazon.awssdk.services.sqs.model.DeleteMessageBatchRequest;
import software.amazon.awssdk.services.sqs.model.DeleteMessageBatchRequestEntry;
import software.amazon.awssdk.services.sqs.model.DeleteMessageBatchResponse;
>>>>>>> REPLACE
<<<<<<< SEARCH
        for (Message m : messages) {
            sqs.deleteMessage(DeleteMessageRequest.builder()
                .queueUrl(queueUrl).receiptHandle(m.receiptHandle()).build());
        }
=======
        for (int start = 0; start < messages.size(); start += 10) { // DeleteMessageBatch takes at most 10 entries
            List<Message> chunk = messages.subList(start, Math.min(start + 10, messages.size()));
            List<DeleteMessageBatchRequestEntry> entries = chunk.stream()
                .map(m -> DeleteMessageBatchRequestEntry.builder()
                    .id(m.messageId()).receiptHandle(m.receiptHandle()).build())
                .collect(Collectors.toList());
            DeleteMessageBatchResponse resp = sqs.deleteMessageBatch(DeleteMessageBatchRequest.builder()
                .queueUrl(queueUrl).entries(entries).build());
            if (resp.hasFailed() && !resp.failed().isEmpty()) {
                throw new IllegalStateException(resp.failed().size() + " message(s) could not be deleted");
            }
        }
>>>>>>> REPLACE'''),
    ("CS-003", "java"): (
        '''import java.util.List;
import java.util.Map;
import software.amazon.awssdk.services.dynamodb.DynamoDbClient;
import software.amazon.awssdk.services.dynamodb.model.AttributeValue;
import software.amazon.awssdk.services.dynamodb.model.ScanRequest;

public class InvoiceStore {
    private final DynamoDbClient dynamo = DynamoDbClient.create();

    public List<Map<String, AttributeValue>> all(String table) {
        return dynamo.scan(ScanRequest.builder().tableName(table).build()).items();
    }
}
''',
        '''<<<<<<< SEARCH
        return dynamo.scan(ScanRequest.builder().tableName(table).build()).items();
=======
        // A scan page holds at most 1 MB; the paginator follows LastEvaluatedKey until the end.
        List<Map<String, AttributeValue>> items = new java.util.ArrayList<>();
        dynamo.scanPaginator(ScanRequest.builder().tableName(table).build()).items().forEach(items::add);
        return items;
>>>>>>> REPLACE'''),
    ("CS-004", "java"): (
        '''import com.amazonaws.services.lambda.runtime.Context;
import com.amazonaws.services.lambda.runtime.RequestHandler;
import software.amazon.awssdk.core.sync.RequestBody;
import software.amazon.awssdk.services.s3.S3Client;
import software.amazon.awssdk.services.s3.model.PutObjectRequest;

public class ArchiveHandler implements RequestHandler<Order, String> {
    public String handleRequest(Order order, Context context) {
        S3Client s3 = S3Client.create();
        s3.putObject(PutObjectRequest.builder().bucket(BUCKET).key(order.id()).build(),
            RequestBody.fromString(order.toJson()));
        return "archived";
    }
}
''',
        '''<<<<<<< SEARCH
public class ArchiveHandler implements RequestHandler<Order, String> {
    public String handleRequest(Order order, Context context) {
        S3Client s3 = S3Client.create();
=======
public class ArchiveHandler implements RequestHandler<Order, String> {
    // Created once per container and reused by warm invocations.
    private static final S3Client s3 = S3Client.create();

    public String handleRequest(Order order, Context context) {
>>>>>>> REPLACE'''),

    # ---------------- C# (AWS SDK for .NET / Azure SDK) ----------------
    ("CS-001", "csharp"): (
        '''using Amazon.DynamoDBv2;
using Amazon.DynamoDBv2.Model;

public class CartStore
{
    private static readonly AmazonDynamoDBClient Dynamo = new AmazonDynamoDBClient();

    public async Task SaveAsync(string table, List<CartItem> items)
    {
        foreach (var item in items)
        {
            await Dynamo.PutItemAsync(table, item.ToAttributes());
        }
    }
}
''',
        '''<<<<<<< SEARCH
        foreach (var item in items)
        {
            await Dynamo.PutItemAsync(table, item.ToAttributes());
        }
=======
        // BatchWriteItem takes at most 25 items; retry the ones DynamoDB could not process.
        foreach (var chunk in items.Chunk(25))
        {
            var request = new Dictionary<string, List<WriteRequest>>
            {
                [table] = chunk.Select(i => new WriteRequest(new PutRequest(i.ToAttributes()))).ToList(),
            };
            while (request.Count > 0)
            {
                var response = await Dynamo.BatchWriteItemAsync(request);
                request = response.UnprocessedItems;
            }
        }
>>>>>>> REPLACE'''),
    ("CS-003", "csharp"): (
        '''using Amazon.S3;
using Amazon.S3.Model;

public class ReportLister
{
    private static readonly IAmazonS3 S3 = new AmazonS3Client();

    public async Task<List<string>> ListAsync(string bucket, string prefix)
    {
        var response = await S3.ListObjectsV2Async(new ListObjectsV2Request { BucketName = bucket, Prefix = prefix });
        return response.S3Objects.Select(o => o.Key).ToList();
    }
}
''',
        '''<<<<<<< SEARCH
        var response = await S3.ListObjectsV2Async(new ListObjectsV2Request { BucketName = bucket, Prefix = prefix });
        return response.S3Objects.Select(o => o.Key).ToList();
=======
        // A page holds at most 1,000 keys; the paginator follows the continuation token.
        var keys = new List<string>();
        var request = new ListObjectsV2Request { BucketName = bucket, Prefix = prefix };
        await foreach (var obj in S3.Paginators.ListObjectsV2(request).S3Objects)
        {
            keys.Add(obj.Key);
        }
        return keys;
>>>>>>> REPLACE'''),
    ("CS-004", "csharp"): (
        '''using Amazon.Lambda.Core;
using Amazon.S3;
using Amazon.S3.Model;

public class OrderFunction
{
    public async Task<string> FunctionHandler(Order order, ILambdaContext context)
    {
        var s3 = new AmazonS3Client();
        await s3.PutObjectAsync(new PutObjectRequest { BucketName = Bucket, Key = order.Id, ContentBody = order.ToJson() });
        return "archived";
    }
}
''',
        '''<<<<<<< SEARCH
public class OrderFunction
{
    public async Task<string> FunctionHandler(Order order, ILambdaContext context)
    {
        var s3 = new AmazonS3Client();
=======
public class OrderFunction
{
    // Created once per container and reused by warm invocations.
    private static readonly IAmazonS3 s3 = new AmazonS3Client();

    public async Task<string> FunctionHandler(Order order, ILambdaContext context)
    {
>>>>>>> REPLACE'''),
}


# Rules whose examples are sent with a request (see module docstring).
EXAMPLE_RULES: frozenset[str] = frozenset({"CS-001"})
ALL_RULES: frozenset[str] = frozenset(r for r, _ in EXAMPLES)


def examples_for(language: str, rules: list[str] | set[str], only: frozenset[str] | None = None) -> str:
    """Prompt text with the worked examples for this language and these rules ('' if none).

    `only` limits which rules get an example (default EXAMPLE_RULES)."""
    only = EXAMPLE_RULES if only is None else only
    parts = []
    for rule in sorted(set(rules) & only):
        ex = EXAMPLES.get((rule, language))
        if ex:
            source, answer = ex
            parts.append(f"Example ({rule}, {language}). File:\n```{language}\n{source}```\nAnswer:\n{answer}")
    if not parts:
        return ""
    return ("Worked examples of the expected answer (other files, same kind of fix). Follow their style: "
            "respect the service's batch limits, handle partial failures, keep behaviour and order, change "
            "nothing else.\n\n" + "\n\n".join(parts))
