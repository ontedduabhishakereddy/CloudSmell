"""CS-004: SDK client/resource created inside a Lambda handler or loop."""


def test_client_in_lambda_handler(findings):
    code = """
    import boto3
    def lambda_handler(event, context):
        s3 = boto3.client("s3")
        return s3
    """
    assert findings(code) == [("CS-004", 4)]


def test_handler_detected_by_event_context_params(findings):
    code = """
    import boto3
    def process(event, context):
        return boto3.resource("dynamodb")
    """
    assert findings(code) == [("CS-004", 4)]


def test_handler_detected_by_name_suffix(findings):
    code = """
    import boto3
    def orders_handler(payload):
        return boto3.client("sqs")
    """
    assert findings(code) == [("CS-004", 4)]


def test_client_in_loop(findings):
    code = """
    import boto3
    def copy(regions):
        for r in regions:
            ec2 = boto3.client("ec2", region_name=r)
    """
    assert findings(code) == [("CS-004", 5)]


def test_session_client_in_handler(findings):
    code = """
    import boto3
    def handler(event, context):
        session = boto3.Session()
        return session.client("s3")
    """
    assert findings(code) == [("CS-004", 5)]


def test_module_level_client_is_quiet(findings):
    code = """
    import boto3
    s3 = boto3.client("s3")
    def lambda_handler(event, context):
        return s3.get_object(Bucket="b", Key=event["key"])
    """
    assert findings(code) == []


def test_client_in_regular_function_is_quiet(findings):
    code = """
    import boto3
    def make_client():
        return boto3.client("s3")
    """
    assert findings(code) == []


def test_message_names_service(findings):
    from cloudsmell_polyglot.catalog import load_catalog
    from cloudsmell_polyglot.plugins.python import analyze

    code = "import boto3\ndef lambda_handler(event, context):\n    boto3.client('s3')\n"
    [f] = analyze(code, "h.py", load_catalog())
    assert f.message == "New S3 client created inside Lambda handler 'lambda_handler'"
    assert f.severity == "error"
