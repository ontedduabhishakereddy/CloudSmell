"""CS-001: cloud SDK call inside a loop over items."""


def test_client_call_in_for_loop(findings):
    code = """
    import boto3
    s3 = boto3.client("s3")
    for k in keys:
        s3.get_object(Bucket="b", Key=k)
    """
    assert findings(code) == [("CS-001", 5)]


def test_call_in_while_loop(findings):
    code = """
    import boto3
    sqs = boto3.client("sqs")
    while items:
        sqs.send_message(QueueUrl=q, MessageBody=items.pop())
    """
    assert findings(code) == [("CS-001", 5)]


def test_call_in_comprehension(findings):
    code = """
    import boto3
    s3 = boto3.client("s3")
    bodies = [s3.get_object(Bucket="b", Key=k)["Body"] for k in keys]
    """
    assert findings(code) == [("CS-001", 4)]


def test_resource_table_call_in_loop(findings):
    code = """
    import boto3
    table = boto3.resource("dynamodb").Table("orders")
    for o in orders:
        table.put_item(Item=o)
    """
    assert findings(code) == [("CS-001", 5)]


def test_self_attribute_client_in_method(findings):
    code = """
    import boto3
    class Repo:
        def __init__(self):
            self.s3 = boto3.client("s3")
        def save_all(self, rows):
            for r in rows:
                self.s3.put_object(Bucket="b", Key=r.id, Body=r.body)
    """
    assert findings(code) == [("CS-001", 8)]


def test_resource_collection_item_in_loop(findings):
    code = """
    import boto3
    bucket = boto3.resource("s3").Bucket("b")
    for obj in bucket.objects.all():
        obj.delete()
    """
    assert findings(code) == [("CS-001", 5)]


def test_aliased_import(findings):
    code = """
    import boto3 as b3
    from boto3 import client
    s3 = b3.client("s3")
    ddb = client("dynamodb")
    for k in keys:
        s3.head_object(Bucket="b", Key=k)
        ddb.get_item(TableName="t", Key=k)
    """
    assert findings(code) == [("CS-001", 7), ("CS-001", 8)]


def test_call_outside_loop_is_quiet(findings):
    code = """
    import boto3
    s3 = boto3.client("s3")
    s3.put_object(Bucket="b", Key="k", Body=b"")
    for k in keys:
        print(k)
    """
    assert findings(code) == []


def test_loop_iterable_is_evaluated_once(findings):
    code = """
    import boto3
    s3 = boto3.client("s3")
    for b in s3.list_buckets()["Buckets"]:
        print(b)
    """
    assert findings(code, "CS-001") == []


def test_batch_operations_are_quiet(findings):
    code = """
    import boto3
    s3 = boto3.client("s3")
    ddb = boto3.client("dynamodb")
    sqs = boto3.client("sqs")
    for chunk in chunks:
        s3.delete_objects(Bucket="b", Delete={"Objects": chunk})
        ddb.batch_write_item(RequestItems=chunk)
        sqs.send_message_batch(QueueUrl=q, Entries=chunk)
    """
    assert findings(code) == []


def test_batch_writer_is_quiet(findings):
    code = """
    import boto3
    table = boto3.resource("dynamodb").Table("orders")
    with table.batch_writer() as batch:
        for o in orders:
            batch.put_item(Item=o)
    """
    assert findings(code) == []


def test_pagination_loop_is_quiet(findings):
    code = """
    import boto3
    s3 = boto3.client("s3")
    kwargs = {"Bucket": "b"}
    while True:
        resp = s3.list_objects_v2(**kwargs)
        if not resp.get("IsTruncated"):
            break
        kwargs["ContinuationToken"] = resp["NextContinuationToken"]
    """
    assert findings(code) == []


def test_per_item_call_inside_paginator_pages_is_flagged(findings):
    code = """
    import boto3
    s3 = boto3.client("s3")
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket="b"):
        s3.put_object_tagging(Bucket="b", Key=page["Contents"][0]["Key"], Tagging=t)
        for o in page["Contents"]:
            s3.get_object(Bucket="b", Key=o["Key"])
    """
    assert findings(code) == [("CS-001", 7)]


def test_non_api_client_methods_are_quiet(findings):
    code = """
    import boto3
    s3 = boto3.client("s3")
    urls = [s3.generate_presigned_url("get_object", Params={"Key": k}) for k in keys]
    """
    assert findings(code) == []


def test_non_boto3_objects_are_quiet(findings):
    code = """
    import boto3
    import requests
    for u in urls:
        requests.get(u)
    """
    assert findings(code) == []


def test_file_without_boto3_is_skipped(findings):
    code = """
    for k in keys:
        s3.get_object(Bucket="b", Key=k)
    """
    assert findings(code) == []


def test_ssm_multi_name_operations_are_batches(findings):
    code = """
    import boto3
    ssm = boto3.client("ssm")
    for start in range(0, len(names), 10):
        ssm.get_parameters(Names=names[start:start + 10])
        ssm.delete_parameters(Names=names[start:start + 10])
    for name in names:
        ssm.get_parameter(Name=name)
    """
    assert findings(code) == [("CS-001", 8)]
