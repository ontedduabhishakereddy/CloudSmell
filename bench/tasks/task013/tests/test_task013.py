from conftest import put_files

OTHERS = {"customers/c-4/a.pdf": 999, "exports/c-42.csv": 50}


def test_counts_customer_files(solution, s3, bucket):
    put_files(s3, bucket, {"customers/c-42/a.pdf": 100, "customers/c-42/b/c.json": 20, **OTHERS})
    assert solution.lambda_handler({"customer_id": "c-42"}, None) == {"files": 2, "bytes": 120}


def test_more_than_one_page(solution, s3, bucket):
    # S3 lists at most 1,000 keys per call.
    files = {f"customers/c-42/events/{i:05d}.json": i % 50 for i in range(1100)}
    put_files(s3, bucket, {**files, **OTHERS})
    assert solution.lambda_handler({"customer_id": "c-42"}, None) == {"files": 1100, "bytes": sum(files.values())}


def test_customer_without_files(solution, s3, bucket):
    put_files(s3, bucket, OTHERS)
    assert solution.lambda_handler({"customer_id": "c-42"}, None) == {"files": 0, "bytes": 0}
