from conftest import make_order, seed


def test_finds_orders_oldest_first(solution, table):
    seed(table, [make_order(i, "pending") for i in (7, 2, 5)] + [make_order(i, "shipped") for i in (1, 3)])
    result = solution.lambda_handler({"status": "pending"}, None)
    assert result == {"order_ids": ["o-00002", "o-00005", "o-00007"], "count": 3}


def test_more_than_one_page(solution, table):
    # DynamoDB returns at most 1 MB per query call; 400 orders of 4 KB is ~1.6 MB.
    pending = [make_order(i, "pending", notes_kb=4) for i in range(400)]
    seed(table, pending + [make_order(i, "shipped") for i in range(400, 410)])
    result = solution.lambda_handler({"status": "pending"}, None)
    assert result["count"] == 400
    assert result["order_ids"] == [o["order_id"] for o in pending]


def test_no_matching_orders(solution, table):
    seed(table, [make_order(1, "shipped")])
    assert solution.lambda_handler({"status": "pending"}, None) == {"order_ids": [], "count": 0}
