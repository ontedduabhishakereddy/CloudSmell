from conftest import all_items, make_order


def by_id(orders):
    return sorted(orders, key=lambda o: o["order_id"])


def test_saves_orders(solution, table):
    orders = [make_order(i) for i in range(3)]
    assert solution.lambda_handler({"orders": orders}, None) == {"saved": 3}
    assert all_items(table) == by_id(orders)


def test_saves_many_orders(solution, table):
    orders = [make_order(i) for i in range(120)]
    assert solution.lambda_handler({"orders": orders}, None) == {"saved": 120}
    assert all_items(table) == by_id(orders)


def test_replaces_existing_order(solution, table):
    table.put_item(Item=make_order(1, status="old"))
    assert solution.lambda_handler({"orders": [make_order(1, status="shipped")]}, None) == {"saved": 1}
    assert all_items(table) == [make_order(1, status="shipped")]


def test_no_orders(solution, table):
    assert solution.lambda_handler({"orders": []}, None) == {"saved": 0}
    assert all_items(table) == []
