"""Java and C# plugins: CS-001, CS-003, CS-004 for the AWS SDKs and the Azure SDK.

Each snippet marks the findings it expects with a `// <- CS-xxx` comment on the
line; `check()` compares the analyzer's findings with those markers.
"""

import re
from pathlib import Path

import pytest

from cloudsmell_polyglot.catalog import load_catalog
from cloudsmell_polyglot.cli import main
from cloudsmell_polyglot.engine import scan
from cloudsmell_polyglot.plugins import csharp, java

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def marked(code):
    return sorted((m, i) for i, line in enumerate(code.splitlines(), 1) for m in re.findall(r"// <- (CS-\d{3})", line))


def check(analyze, code, path):
    assert sorted((f.rule_id, f.line) for f in analyze(code, path, load_catalog())) == marked(code)


def jcheck(code):
    check(java.analyze, code, "A.java")


def ccheck(code):
    check(csharp.analyze, code, "A.cs")


JAVA_AWS = """import software.amazon.awssdk.services.dynamodb.DynamoDbClient;
import software.amazon.awssdk.services.dynamodb.model.*;
import software.amazon.awssdk.services.s3.S3Client;
import software.amazon.awssdk.services.s3.model.*;
"""
CS_AWS = "using Amazon.DynamoDBv2;\nusing Amazon.DynamoDBv2.Model;\nusing Amazon.S3;\nusing Amazon.S3.Model;\n"


# -- Java: AWS SDK v2 ---------------------------------------------------------------

@pytest.mark.parametrize("loop", [
    "for (String id : ids) {{\n  {call}\n}}",
    "for (int i = 0; i < ids.size(); i++) {{\n  String id = ids.get(i);\n  {call}\n}}",
    "while (!ids.isEmpty()) {{\n  String id = ids.remove(0);\n  {call}\n}}",
    "do {{\n  String id = ids.remove(0);\n  {call}\n}} while (!ids.isEmpty());",
    "ids.forEach(id -> {{\n  {call}\n}});",
    "ids.stream().map(id ->\n  {call}\n).toList();",
])
def test_java_call_inside_loops(loop):
    call = 'ddb.getItem(b -> b.tableName("t").key(key(id))); // <- CS-001'
    jcheck(JAVA_AWS + "class A {\n  DynamoDbClient ddb = DynamoDbClient.create();\n  void load(List<String> ids) {\n"
           + loop.format(call=call) + "\n  }\n}\n")


def test_java_message_and_injected_client():
    code = JAVA_AWS + """class A {
  private final DynamoDbClient ddb;
  A(DynamoDbClient ddb) { this.ddb = ddb; }
  void load(List<String> ids) {
    for (String id : ids) { ddb.getItem(b -> b.tableName("t")); } // <- CS-001
  }
}
"""
    jcheck(code)
    [f] = java.analyze(code, "A.java", load_catalog())
    assert f.message == "DynamoDB getItem called inside for-each loop" and f.severity == "error"


def test_java_batch_and_paginated_code_is_quiet():
    jcheck(JAVA_AWS + """class A {
  static final DynamoDbClient DDB = DynamoDbClient.create();
  static final S3Client S3 = S3Client.builder().build();
  void run(List<String> ids) {
    for (int i = 0; i < ids.size(); i += 100) { DDB.batchGetItem(b -> b.requestItems(Map.of())); }
    for (ListObjectsV2Response page : S3.listObjectsV2Paginator(b -> b.bucket("b"))) { count += page.keyCount(); }
    Map<String, AttributeValue> start = null;
    do {
      QueryResponse r = DDB.query(b -> b.tableName("t").exclusiveStartKey(start));
      start = r.lastEvaluatedKey();
    } while (start != null && !start.isEmpty());
    S3.listObjectsV2(b -> b.bucket("b").maxKeys(10));
  }
}
""")


def test_java_first_page_only():
    jcheck(JAVA_AWS + """class A {
  S3Client s3 = S3Client.create();
  List<S3Object> keys() {
    return s3.listObjectsV2(b -> b.bucket("b")).contents(); // <- CS-003
  }
}
""")


@pytest.mark.parametrize("handler", [
    "public String handleRequest(Map<String, Object> event, Context context) {{\n    {body}\n  }}",
    "public String process(Object input, Context context) {{\n    {body}\n  }}",
    "public void ordersHandler() {{\n    {body}\n  }}",
])
def test_java_client_in_handler(handler):
    body = "S3Client s3 = S3Client.builder().region(Region.US_EAST_1).build(); // <- CS-004"
    jcheck(JAVA_AWS + "class A {\n  " + handler.format(body=body) + "\n}\n")


def test_java_client_in_loop_but_not_in_constructor_or_helper():
    jcheck(JAVA_AWS + """class A {
  private final S3Client s3;
  A() { s3 = S3Client.create(); }
  S3Client make() { return S3Client.create(); }
  void run(List<String> regions) {
    for (String r : regions) { DynamoDbClient c = DynamoDbClient.create(); c.close(); } // <- CS-004
  }
}
""")


def test_java_azure_blob_and_cosmos():
    jcheck("""import com.azure.storage.blob.*;
import com.azure.cosmos.*;
import com.microsoft.azure.functions.annotation.FunctionName;
class A {
  @FunctionName("f")
  public void run(List<String> ids) {
    BlobServiceClient svc = new BlobServiceClientBuilder().connectionString("x").buildClient(); // <- CS-004
    BlobContainerClient c = svc.getBlobContainerClient("c");
    for (String id : ids) {
      String url = c.getBlobClient(id).getBlobUrl();
      c.getBlobClient(id).delete(); // <- CS-001
    }
  }
  void cosmos(CosmosContainer container, List<String> ids) {
    for (String id : ids) { container.readItem(id, new PartitionKey(id), Map.class); } // <- CS-001
    container.executeBulkOperations(ops);
  }
}
""")


def test_java_file_without_cloud_sdk_is_ignored():
    jcheck("import java.util.List;\nclass A { void f() { for (String x : xs) { client.getItem(x); } } }\n")


# -- C#: AWS SDK for .NET ---------------------------------------------------------------

@pytest.mark.parametrize("loop", [
    "foreach (var id in ids)\n{{\n    {call}\n}}",
    "for (var i = 0; i < ids.Count; i++)\n{{\n    var id = ids[i];\n    {call}\n}}",
    "while (ids.Count > 0)\n{{\n    var id = ids[0];\n    {call}\n}}",
    "await Task.WhenAll(ids.Select(async id =>\n{{\n    {call}\n}}));",
    "Parallel.ForEach(ids, id =>\n{{\n    {call}\n}});",
])
def test_csharp_call_inside_loops(loop):
    call = 'await Db.GetItemAsync("orders", Key(id)); // <- CS-001'
    ccheck(CS_AWS + "class A\n{\n  static readonly IAmazonDynamoDB Db = new AmazonDynamoDBClient();\n  async Task Load(List<string> ids)\n  {\n"
           + loop.format(call=call) + "\n  }\n}\n")


def test_csharp_message_and_injected_interface():
    code = CS_AWS + """class A
{
    private readonly IAmazonS3 _s3;
    public A(IAmazonS3 s3) { _s3 = s3; }
    async Task Delete(List<string> keys)
    {
        foreach (var k in keys) { await _s3.DeleteObjectAsync("b", k); } // <- CS-001
    }
}
"""
    ccheck(code)
    [f] = csharp.analyze(code, "A.cs", load_catalog())
    assert f.message == "S3 DeleteObjectAsync called inside foreach loop"


def test_csharp_batch_and_paginated_code_is_quiet():
    ccheck(CS_AWS + """class A
{
    static readonly IAmazonDynamoDB Ddb = new AmazonDynamoDBClient();
    static readonly IAmazonS3 S3 = new AmazonS3Client();
    async Task Run(List<string> ids)
    {
        for (var i = 0; i < ids.Count; i += 100) { await Ddb.BatchGetItemAsync(new BatchGetItemRequest()); }
        await foreach (var page in S3.Paginators.ListObjectsV2(new ListObjectsV2Request { BucketName = "b" }).Responses) { }
        Dictionary<string, AttributeValue> start = null;
        do
        {
            var r = await Ddb.QueryAsync(new QueryRequest { TableName = "t", ExclusiveStartKey = start });
            start = r.LastEvaluatedKey;
        } while (start != null && start.Count > 0);
        await S3.ListObjectsV2Async(new ListObjectsV2Request { BucketName = "b", MaxKeys = 10 });
    }
}
""")


def test_csharp_first_page_only():
    ccheck(CS_AWS + """class A
{
    IAmazonDynamoDB db = new AmazonDynamoDBClient();
    async Task<List<Dictionary<string, AttributeValue>>> All() =>
        (await db.ScanAsync(new ScanRequest { TableName = "t" })).Items; // <- CS-003
}
""")


@pytest.mark.parametrize("handler", [
    "public async Task FunctionHandler(Input input, ILambdaContext context)\n  {{\n    {body}\n  }}",
    "public async Task Process(Input input, ILambdaContext context)\n  {{\n    {body}\n  }}",
    "[Function(\"Orders\")]\n  public async Task Run(Input input)\n  {{\n    {body}\n  }}",
])
def test_csharp_client_in_handler(handler):
    body = "var s3 = new AmazonS3Client(); // <- CS-004"
    ccheck(CS_AWS + "class A\n{\n  " + handler.format(body=body) + "\n}\n")


def test_csharp_azure_cosmos():
    ccheck("""using Microsoft.Azure.Cosmos;
class A
{
    async Task Load(Container carts, List<string> ids)
    {
        foreach (var id in ids)
        {
            var c = new CosmosClient("conn"); // <- CS-004
            await carts.ReadItemAsync<Cart>(id, new PartitionKey(id)); // <- CS-001
        }
        await carts.ReadManyItemsAsync<Cart>(ids.Select(i => (i, new PartitionKey(i))).ToList());
        var it = carts.GetItemQueryIterator<Cart>("SELECT * FROM c");
        var first = await it.ReadNextAsync(); // <- CS-003
    }
}
""")


def test_csharp_cosmos_bulk_execution_is_not_flagged():
    ccheck("""using Microsoft.Azure.Cosmos;
class A
{
    static readonly CosmosClient Client = new CosmosClient("conn", new CosmosClientOptions { AllowBulkExecution = true });
    async Task Save(List<Cart> carts)
    {
        var c = Client.GetContainer("shop", "carts");
        await Task.WhenAll(carts.Select(cart => c.CreateItemAsync(cart)));
        var it = c.GetItemQueryIterator<Cart>("SELECT * FROM c");
        while (it.HasMoreResults) { await it.ReadNextAsync(); }
    }
}
""")


def test_csharp_file_without_cloud_sdk_is_ignored():
    ccheck("using System;\nclass A { void F() { foreach (var x in xs) { client.GetItemAsync(x); } } }\n")


# -- samples, engine, Fix All syntax checks --------------------------------------------------

def _marked_files(app):
    out = set()
    for f in app.iterdir():
        for i, line in enumerate(f.read_text().splitlines(), 1):
            if "// smell: " in line:
                out.add((f.name, i, line.split("// smell: ")[1].strip()))
    return out


@pytest.mark.parametrize("bad,good", [("java_bad_app", "java_good_app"), ("cs_bad_app", "cs_good_app")])
def test_sample_apps(bad, good):
    found = {(Path(f.file).name, f.line, f.rule_id) for f in scan([str(EXAMPLES / bad)])}
    assert found == _marked_files(EXAMPLES / bad)
    assert {r for *_, r in found} == {"CS-001", "CS-003", "CS-004"}
    assert scan([str(EXAMPLES / good)]) == []


def test_one_scan_covers_all_four_languages(capsys):
    apps = ["bad_app", "ts_bad_app", "java_bad_app", "cs_bad_app"]
    assert main(["scan", *[str(EXAMPLES / a) for a in apps], "--format", "text"]) == 1
    out = capsys.readouterr().out
    assert all(ext in out for ext in ("handler.py", "handler.ts", "OrderArchiver.java", "OrderFunction.cs"))


def test_build_output_folders_are_skipped(tmp_path):
    src = (EXAMPLES / "java_bad_app" / "OrderArchiver.java").read_text()
    for d in ("target/classes", "obj/Debug", ".gradle/x"):
        (tmp_path / d).mkdir(parents=True)
        (tmp_path / d / "Copy.java").write_text(src)
    assert scan([str(tmp_path)]) == []


def test_fix_all_rejects_broken_java_and_csharp():
    from oracle.autofix import fix_all

    java_bad = (EXAMPLES / "java_bad_app" / "OrderArchiver.java").read_text()
    java_good = (EXAMPLES / "java_good_app" / "OrderArchiver.java").read_text()
    cs_bad = (EXAMPLES / "cs_bad_app" / "CartStore.cs").read_text()
    cs_good = (EXAMPLES / "cs_good_app" / "CartStore.cs").read_text()
    answers = iter([f"```java\n{java_good.replace('return total;', 'return total')}```", f"```java\n{java_good}```",
                    f"```csharp\n{cs_good.replace('return result;', 'return result')}```", f"```csharp\n{cs_good}```"])
    prompts = []

    def llm(system, prompt):
        prompts.append(prompt)
        return next(answers)

    state = fix_all({"OrderArchiver.java": java_bad, "CartStore.cs": cs_bad}, llm)
    assert [f.status for f in state.files] == ["fixed", "fixed"]
    assert "Java syntax errors (line" in prompts[1] and "```java" in prompts[0]
    assert "C# syntax errors (line" in prompts[3] and "```csharp" in prompts[2]


def test_java_blob_batch_with_response_in_chunk_loop_is_not_n_plus_one():
    src = """
import java.util.List;
import com.azure.storage.blob.batch.BlobBatch;
import com.azure.storage.blob.batch.BlobBatchClient;

public class Cleaner {
    private final BlobBatchClient batchClient;
    public void clean(List<List<String>> chunks) {
        for (List<String> chunk : chunks) {
            BlobBatch batch = batchClient.getBlobBatch();
            batchClient.submitBatchWithResponse(batch, false, null, null);
        }
    }
}
"""
    from cloudsmell_polyglot.plugins.java import analyze
    assert [f for f in analyze(src, "Cleaner.java", load_catalog()) if f.rule_id == "CS-001"] == []
