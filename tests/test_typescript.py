"""TypeScript plugin: CS-001, CS-003 and CS-004 for AWS SDK v3 and Azure SDK code.

Each snippet marks the findings it expects with a `// <- CS-xxx` comment on
the line; `check()` compares the analyzer's findings with those markers.
"""

import re
from pathlib import Path

import pytest

from cloudsmell_polyglot.catalog import load_catalog
from cloudsmell_polyglot.cli import main
from cloudsmell_polyglot.engine import scan
from cloudsmell_polyglot.plugins.typescript import analyze

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"

DDB = 'import { DynamoDBClient, GetItemCommand, QueryCommand, BatchGetItemCommand, paginateQuery } from "@aws-sdk/client-dynamodb";\n'
S3 = 'import { S3Client, S3, PutObjectCommand, ListObjectsV2Command, DeleteObjectsCommand, paginateListObjectsV2 } from "@aws-sdk/client-s3";\n'
BLOB = 'import { BlobServiceClient } from "@azure/storage-blob";\n'
COSMOS = 'import { CosmosClient } from "@azure/cosmos";\n'


def findings(code: str, path: str = "snippet.ts"):
    return analyze(code, path, load_catalog())


def marked(code: str):
    """(rule_id, line) for every '// <- CS-xxx' marker in the snippet."""
    return sorted((m, i) for i, line in enumerate(code.splitlines(), 1) for m in re.findall(r"// <- (CS-\d{3})", line))


def check(code: str, path: str = "snippet.ts"):
    assert sorted((f.rule_id, f.line) for f in findings(code, path)) == marked(code)


# -- CS-001: N+1 cloud calls ---------------------------------------------------

@pytest.mark.parametrize("loop", [
    "for (const id of ids) {{\n  {call}\n}}",
    "for (let i = 0; i < ids.length; i++) {{\n  const id = ids[i];\n  {call}\n}}",
    "while (ids.length) {{\n  const id = ids.pop();\n  {call}\n}}",
    "do {{\n  const id = ids.pop();\n  {call}\n}} while (ids.length);",
    "ids.forEach(async (id) => {{\n  {call}\n}});",
    "await Promise.all(ids.map(async (id) => {{\n  {call}\n}}));",
])
def test_send_inside_loops(loop):
    call = 'await ddb.send(new GetItemCommand({ TableName: "t", Key: { id: { S: id } } })); // <- CS-001'
    check(DDB + "const ddb = new DynamoDBClient({});\nexport async function load(ids: string[]) {\n" + loop.format(call=call) + "\n}\n")


def test_message_names_service_command_and_loop():
    code = DDB + """
const ddb = new DynamoDBClient({});
export async function load(ids: string[]) {
  for (const id of ids) { await ddb.send(new GetItemCommand({ TableName: "t", Key: {} })); }
}
"""
    [f] = findings(code)
    assert f.message == "DynamoDB GetItemCommand called inside for...of loop"
    assert f.severity == "error"


def test_command_bound_to_variable():
    check(DDB + """
const ddb = new DynamoDBClient({});
export async function load(ids: string[]) {
  for (const id of ids) {
    const cmd = new GetItemCommand({ TableName: "t", Key: {} });
    await ddb.send(cmd); // <- CS-001
  }
}
""")


def test_aggregated_client_method_in_loop():
    check(S3 + """
const s3 = new S3({});
export async function put(keys: string[]) {
  for (const k of keys) {
    await s3.putObject({ Bucket: "b", Key: k, Body: "" }); // <- CS-001
  }
}
""")


def test_class_field_client_and_require_syntax():
    check("""
const { SQSClient, SendMessageCommand } = require("@aws-sdk/client-sqs");
class Forwarder {
  private sqs = new SQSClient({});
  async forward(orders: any[]) {
    for (const o of orders) {
      await this.sqs.send(new SendMessageCommand({ QueueUrl: "q", MessageBody: "x" })); // <- CS-001
    }
  }
}
""")


def test_namespace_import():
    check("""
import * as dynamo from "@aws-sdk/client-dynamodb";
const ddb = new dynamo.DynamoDBClient({});
export async function load(ids: string[]) {
  for (const id of ids) {
    await ddb.send(new dynamo.GetItemCommand({ TableName: "t", Key: {} })); // <- CS-001
  }
}
""")


def test_lib_dynamodb_document_client():
    check("""
import { DynamoDBClient } from "@aws-sdk/client-dynamodb";
import { DynamoDBDocumentClient, GetCommand } from "@aws-sdk/lib-dynamodb";
const doc = DynamoDBDocumentClient.from(new DynamoDBClient({}));
export const load = (ids: string[]) =>
  Promise.all(ids.map((id) => doc.send(new GetCommand({ TableName: "t", Key: { id } })))); // <- CS-001
""")


def test_batch_commands_and_chunk_loops_are_not_flagged():
    check(DDB + S3 + """
const ddb = new DynamoDBClient({});
const s3 = new S3Client({});
export async function run(ids: string[], keys: string[]) {
  for (let i = 0; i < ids.length; i += 100) { await ddb.send(new BatchGetItemCommand({ RequestItems: {} })); }
  for (let i = 0; i < keys.length; i += 1000) { await s3.send(new DeleteObjectsCommand({ Bucket: "b", Delete: { Objects: [] } })); }
}
""")


def test_one_call_per_page_is_not_flagged():
    check(DDB + """
const ddb = new DynamoDBClient({});
export async function all() {
  let key: any;
  do {
    const r = await ddb.send(new QueryCommand({ TableName: "t", ExclusiveStartKey: key }));
    key = r.LastEvaluatedKey;
  } while (key);
}
""")


def test_calls_on_paginator_pages_are_not_flagged():
    check(S3 + """
const s3 = new S3Client({});
export async function count() {
  let n = 0;
  for await (const page of paginateListObjectsV2({ client: s3 }, { Bucket: "b" })) { n += page.KeyCount ?? 0; }
  return n;
}
""")


def test_azure_blob_call_in_loop():
    check(BLOB + """
const svc = BlobServiceClient.fromConnectionString("x");
export async function remove(names: string[]) {
  const container = svc.getContainerClient("c");
  for (const n of names) {
    await container.getBlobClient(n).delete(); // <- CS-001
  }
}
""")


def test_azure_cosmos_point_read_in_loop_but_not_bulk():
    check(COSMOS + """
const cosmos = new CosmosClient("x");
export async function load(ids: string[]) {
  const container = cosmos.database("d").container("c");
  for (const id of ids) {
    await container.item(id, id).read(); // <- CS-001
  }
  await container.items.bulk(ids.map((id) => ({ operationType: "Read", id, partitionKey: id })));
}
""")


def test_sub_client_factories_are_not_api_calls():
    check(BLOB + """
const svc = BlobServiceClient.fromConnectionString("x");
export function clients(names: string[]) {
  return names.map((n) => svc.getContainerClient("c").getBlockBlobClient(n));
}
""")


# -- CS-003: missing pagination ----------------------------------------------------

def test_query_without_pagination():
    check(DDB + """
const ddb = new DynamoDBClient({});
export async function load() {
  const r = await ddb.send(new QueryCommand({ TableName: "t" })); // <- CS-003
  return r.Items;
}
""")


@pytest.mark.parametrize("input_", ['{ Bucket: "b", MaxKeys: 10 }', '{ Bucket: "b", ContinuationToken: token }'])
def test_page_size_or_token_in_input_is_not_flagged(input_):
    check(S3 + "const s3 = new S3Client({});\nexport async function first(token?: string) {\n"
          f"  return s3.send(new ListObjectsV2Command({input_}));\n}}\n")


def test_aggregated_list_call_without_pagination():
    check(S3 + """
const s3 = new S3({});
export const list = () => s3.listObjectsV2({ Bucket: "b" }); // <- CS-003
""")


def test_cosmos_fetch_next_once_is_flagged():
    check(COSMOS + """
const cosmos = new CosmosClient("x");
export async function first() {
  const items = cosmos.database("d").container("c").items;
  return (await items.query("SELECT * FROM c").fetchNext()).resources; // <- CS-003
}
""")


def test_cosmos_fetch_all_and_paging_loop_are_not_flagged():
    check(COSMOS + """
const cosmos = new CosmosClient("x");
export async function all() {
  const items = cosmos.database("d").container("c").items;
  const { resources } = await items.query("SELECT * FROM c").fetchAll();
  const it = items.query("SELECT * FROM c");
  while (it.hasMoreResults()) { await it.fetchNext(); }
  return resources;
}
""")


def test_azure_first_page_only():
    check(BLOB + """
const svc = BlobServiceClient.fromConnectionString("x");
export async function firstPage() {
  return (await svc.getContainerClient("c").listBlobsFlat().byPage().next()).value; // <- CS-003
}
""")


# -- CS-004: client per call -------------------------------------------------------

@pytest.mark.parametrize("handler", [
    "export const handler = async (event: any) => {{\n  {body}\n}};",
    "export async function handler(event: any) {{\n  {body}\n}}",
    "exports.handler = async function (event, context) {{\n  {body}\n}};",
    "export async function processOrders(event: any, context: any) {{\n  {body}\n}}",
    "export const ordersHandler = async () => {{\n  {body}\n}};",
])
def test_client_created_in_lambda_handler(handler):
    check(DDB + handler.format(body="const ddb = new DynamoDBClient({}); // <- CS-004\n  return ddb;") + "\n")


def test_client_created_in_loop():
    check(DDB + """
export async function run(tables: string[]) {
  for (const t of tables) {
    const c = new DynamoDBClient({}); // <- CS-004
    c.destroy();
  }
}
""")


def test_module_level_client_and_plain_function_are_not_flagged():
    check(DDB + """
const shared = new DynamoDBClient({});
export function makeClient(region: string) { return new DynamoDBClient({ region }); }
""")


def test_azure_functions_handler():
    code = BLOB + """
export async function upload(request: HttpRequest, context: InvocationContext) {
  const svc = BlobServiceClient.fromConnectionString(process.env.CONN!); // <- CS-004
  return svc;
}
"""
    check(code)
    assert findings(code)[0].message == "New Azure Blob Storage client created inside function handler 'upload'"


# -- files and engine --------------------------------------------------------------

def test_files_without_cloud_sdk_imports_are_ignored():
    check("for (const x of xs) { await client.send(new GetItemCommand({})); }\n")


def test_tsx_files_are_parsed():
    check(DDB + """
const ddb = new DynamoDBClient({});
export function List({ ids }: { ids: string[] }) {
  ids.forEach((id) => ddb.send(new GetItemCommand({ TableName: "t", Key: {} }))); // <- CS-001
  return <ul>{ids.map((id) => <li key={id}>{id}</li>)}</ul>;
}
""", path="List.tsx")


def _marked_files(app: Path):
    marked_ = set()
    for f in app.glob("*.ts"):
        for i, line in enumerate(f.read_text().splitlines(), 1):
            if "// smell: " in line:
                marked_.add((f.name, i, line.split("// smell: ")[1].strip()))
    return marked_


def test_ts_bad_app_findings_match_markers():
    found = {(Path(f.file).name, f.line, f.rule_id) for f in scan([str(EXAMPLES / "ts_bad_app")])}
    assert found == _marked_files(EXAMPLES / "ts_bad_app")
    assert {r for *_, r in found} == {"CS-001", "CS-003", "CS-004"}


def test_ts_good_app_is_clean():
    assert scan([str(EXAMPLES / "ts_good_app")]) == []


def test_one_scan_covers_python_and_typescript(capsys):
    assert main(["scan", str(EXAMPLES / "bad_app"), str(EXAMPLES / "ts_bad_app"), "--format", "text"]) == 1
    out = capsys.readouterr().out
    assert "handler.py" in out and "handler.ts" in out
