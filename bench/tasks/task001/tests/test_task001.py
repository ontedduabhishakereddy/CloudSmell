from conftest import make_order


def seed(table, n):
    with table.batch_writer() as batch:
        for i in range(n):
            batch.put_item(Item=make_order(i))


def test_loads_requested_orders_in_order(solution, table):
    seed(table, 20)
    ids = ["o-5", "o-1", "o-17", "o-3"]
    result = solution.lambda_handler({"order_ids": ids}, None)
    assert result == {"orders": [make_order(i) for i in (5, 1, 17, 3)], "missing": []}


def test_reports_missing_ids(solution, table):
    seed(table, 5)
    result = solution.lambda_handler({"order_ids": ["o-2", "nope-1", "o-4", "nope-2"]}, None)
    assert result == {"orders": [make_order(2), make_order(4)], "missing": ["nope-1", "nope-2"]}


def test_large_batch(solution, table):
    seed(table, 260)
    ids = [f"o-{i}" for i in range(250)]
    result = solution.lambda_handler({"order_ids": ids}, None)
    assert result["orders"] == [make_order(i) for i in range(250)]
    assert result["missing"] == []


def test_empty_request(solution, table):
    assert solution.lambda_handler({"order_ids": []}, None) == {"orders": [], "missing": []}
