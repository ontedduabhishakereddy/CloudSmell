from conftest import keys, make_order, seed


def key(o):
    return (o["customer_id"], o["order_id"])


def test_moves_closed_orders(solution, tables):
    orders, archive = tables
    closed = [make_order("c-1", i, "closed") for i in (1, 3)]
    kept = [make_order("c-1", 2, "open"), make_order("c-2", 4, "closed")]
    seed(orders, closed + kept)
    assert solution.lambda_handler({"customer_id": "c-1"}, None) == {"archived": 2}
    assert keys(orders) == sorted(map(key, kept))
    assert keys(archive) == sorted(map(key, closed))
    assert archive.get_item(Key={"customer_id": "c-1", "order_id": "o-00001"})["Item"] == closed[0]


def test_more_than_one_page(solution, tables):
    # DynamoDB reads at most 1 MB per query call; 400 orders of 4 KB is ~1.6 MB.
    orders, archive = tables
    all_orders = [make_order("c-1", i, "closed" if i % 4 else "open", notes_kb=4) for i in range(400)]
    seed(orders, all_orders)
    closed = [o for o in all_orders if o["status"] == "closed"]
    assert solution.lambda_handler({"customer_id": "c-1"}, None) == {"archived": len(closed)}
    assert keys(archive) == sorted(map(key, closed))
    assert keys(orders) == sorted(key(o) for o in all_orders if o["status"] == "open")


def test_nothing_to_archive(solution, tables):
    orders, archive = tables
    seed(orders, [make_order("c-1", 1, "open")])
    assert solution.lambda_handler({"customer_id": "c-1"}, None) == {"archived": 0}
    assert keys(archive) == []
