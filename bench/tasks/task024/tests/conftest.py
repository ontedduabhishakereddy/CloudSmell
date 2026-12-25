import importlib.util
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import boto3
import botocore.client
import botocore.exceptions
import pytest

QUERY_LIMIT = 500


@pytest.fixture(scope="session", autouse=True)
def query_limit():
    """Make GetMetricData reject more than 500 queries, as CloudWatch does.
    Emulators (moto) accept any number, which would let a solution that
    ignores the limit pass here and fail on AWS."""
    inner = botocore.client.BaseClient._make_api_call

    def make_api_call(self, operation_name, api_params):
        if operation_name == "GetMetricData" and len(api_params.get("MetricDataQueries", [])) > QUERY_LIMIT:
            raise botocore.exceptions.ClientError(
                {"Error": {"Code": "ValidationError",
                           "Message": f"MetricDataQueries accepts at most {QUERY_LIMIT} queries"}},
                operation_name,
            )
        return inner(self, operation_name, api_params)

    botocore.client.BaseClient._make_api_call = make_api_call
    yield
    botocore.client.BaseClient._make_api_call = inner


@pytest.fixture(scope="session")
def solution():
    """The code under test: CCG_SOLUTION_DIR/handler.py."""
    path = Path(os.environ["CCG_SOLUTION_DIR"], "handler.py")
    spec = importlib.util.spec_from_file_location("solution_handler", path)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(path.parent))
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def namespace():
    return "Shop-" + uuid.uuid4().hex[:8]


def put_sales(namespace, sales):
    """sales: {store: [values]}, recorded a few minutes ago."""
    cw = boto3.client("cloudwatch")
    when = datetime.now(timezone.utc) - timedelta(minutes=5)
    data = [{"MetricName": "OrderValue", "Dimensions": [{"Name": "Store", "Value": store}], "Value": v, "Timestamp": when}
            for store, values in sales.items() for v in values]
    for start in range(0, len(data), 1000):
        cw.put_metric_data(Namespace=namespace, MetricData=data[start:start + 1000])
