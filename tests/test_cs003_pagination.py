"""CS-003: paginated API called without handling the continuation token."""


def test_list_objects_without_pagination(findings):
    code = """
    import boto3
    s3 = boto3.client("s3")
    def keys():
        resp = s3.list_objects_v2(Bucket="b")
        return [o["Key"] for o in resp.get("Contents", [])]
    """
    assert findings(code) == [("CS-003", 5)]


def test_dynamodb_resource_scan_and_query(findings):
    code = """
    import boto3
    table = boto3.resource("dynamodb").Table("t")
    def a():
        return table.scan()["Items"]
    def b(pk):
        return table.query(KeyConditionExpression=pk)["Items"]
    """
    assert findings(code) == [("CS-003", 5), ("CS-003", 7)]


def test_token_loop_is_quiet(findings):
    code = """
    import boto3
    table = boto3.resource("dynamodb").Table("t")
    def all_items():
        items, kwargs = [], {}
        while True:
            resp = table.scan(**kwargs)
            items += resp["Items"]
            if "LastEvaluatedKey" not in resp:
                return items
            kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
    """
    assert findings(code) == []


def test_token_passed_as_kwarg_is_quiet(findings):
    code = """
    import boto3
    sqs = boto3.client("sqs")
    def queues(token):
        return sqs.list_queues(NextToken=token)
    """
    assert findings(code) == []


def test_paginator_is_quiet(findings):
    code = """
    import boto3
    s3 = boto3.client("s3")
    def keys():
        pages = s3.get_paginator("list_objects_v2").paginate(Bucket="b")
        return [o["Key"] for p in pages for o in p.get("Contents", [])]
    """
    assert findings(code) == []


def test_explicit_page_size_is_quiet(findings):
    code = """
    import boto3
    s3 = boto3.client("s3")
    table = boto3.resource("dynamodb").Table("t")
    def exists(prefix):
        return s3.list_objects_v2(Bucket="b", Prefix=prefix, MaxKeys=1)["KeyCount"] > 0
    def latest(pk):
        return table.query(KeyConditionExpression=pk, Limit=10, ScanIndexForward=False)
    """
    assert findings(code) == []


def test_non_paginated_operation_is_quiet(findings):
    code = """
    import boto3
    s3 = boto3.client("s3")
    def head():
        return s3.head_object(Bucket="b", Key="k")
    """
    assert findings(code) == []


def test_severity_is_warning():
    from cloudsmell_polyglot.catalog import load_catalog

    assert load_catalog()["CS-003"].severity == "warning"
