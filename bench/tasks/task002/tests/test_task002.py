from conftest import put_keys


def test_lists_small_prefix(solution, s3, bucket):
    put_keys(s3, bucket, ["orders/2026/11/a.json", "orders/2026/11/b.json", "orders/2026/10/c.json"])
    result = solution.lambda_handler({"prefix": "orders/2026/11/"}, None)
    assert result == {"keys": ["orders/2026/11/a.json", "orders/2026/11/b.json"], "count": 2}


def test_lists_more_than_one_page(solution, s3, bucket):
    # S3 returns at most 1,000 keys per list call.
    wanted = [f"orders/2026/11/{i:05d}.json" for i in range(1150)]
    put_keys(s3, bucket, wanted + [f"orders/2026/10/{i}.json" for i in range(20)])
    result = solution.lambda_handler({"prefix": "orders/2026/11/"}, None)
    assert result["count"] == 1150
    assert result["keys"] == sorted(wanted)


def test_empty_prefix(solution, s3, bucket):
    put_keys(s3, bucket, ["orders/2026/10/x.json"])
    assert solution.lambda_handler({"prefix": "orders/2026/11/"}, None) == {"keys": [], "count": 0}
