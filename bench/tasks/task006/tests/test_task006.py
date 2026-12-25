from conftest import all_keys, put_keys

# c-4 shares the text prefix "customers/c-4" with c-42 and must not be touched.
OTHERS = ["customers/c-4/invoices/2026-10.pdf", "customers/c-4/profile.json", "exports/c-42.csv"]


def test_deletes_customer_files(solution, s3, bucket):
    mine = ["customers/c-42/profile.json", "customers/c-42/invoices/2026-10.pdf", "customers/c-42/invoices/2026-11.pdf"]
    put_keys(s3, bucket, mine + OTHERS)
    assert solution.lambda_handler({"customer_id": "c-42"}, None) == {"deleted": 3}
    assert all_keys(s3, bucket) == sorted(OTHERS)


def test_deletes_more_than_one_page(solution, s3, bucket):
    # S3 lists at most 1,000 keys per call and deletes at most 1,000 per request.
    mine = [f"customers/c-42/events/{i:05d}.json" for i in range(1150)]
    put_keys(s3, bucket, mine + OTHERS)
    assert solution.lambda_handler({"customer_id": "c-42"}, None) == {"deleted": 1150}
    assert all_keys(s3, bucket) == sorted(OTHERS)


def test_customer_without_files(solution, s3, bucket):
    put_keys(s3, bucket, OTHERS)
    assert solution.lambda_handler({"customer_id": "c-42"}, None) == {"deleted": 0}
    assert all_keys(s3, bucket) == sorted(OTHERS)
