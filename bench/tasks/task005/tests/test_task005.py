from conftest import make_order, seed


def test_returns_customer_orders(solution, table):
    mine = [make_order("c-1", i) for i in (3, 1, 2)]
    seed(table, mine + [make_order("c-2", i) for i in range(2)])
    result = solution.lambda_handler({"customer_id": "c-1"}, None)
    assert result == {"orders": [make_order("c-1", i) for i in (1, 2, 3)], "count": 3}


def test_returns_more_than_one_page(solution, table):
    # DynamoDB returns at most 1 MB per query call; 400 orders of 4 KB is ~1.6 MB.
    mine = [make_order("c-1", i, notes_kb=4) for i in range(400)]
    seed(table, mine + [make_order("c-2", i) for i in range(5)])
    result = solution.lambda_handler({"customer_id": "c-1"}, None)
    assert result["count"] == 400
    assert [o["order_id"] for o in result["orders"]] == [o["order_id"] for o in mine]
    assert result["orders"][399] == mine[399]


def test_unknown_customer(solution, table):
    seed(table, [make_order("c-2", 1)])
    assert solution.lambda_handler({"customer_id": "c-9"}, None) == {"orders": [], "count": 0}
