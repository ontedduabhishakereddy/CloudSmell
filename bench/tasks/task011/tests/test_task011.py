from conftest import remaining_ids, seed


def test_deletes_orders(solution, table):
    seed(table, 5)
    assert solution.lambda_handler({"order_ids": ["o-1", "o-3"]}, None) == {"deleted": 2}
    assert remaining_ids(table) == ["o-0", "o-2", "o-4"]


def test_deletes_many_orders(solution, table):
    seed(table, 130)
    ids = [f"o-{i}" for i in range(120)]
    assert solution.lambda_handler({"order_ids": ids}, None) == {"deleted": 120}
    assert remaining_ids(table) == sorted(f"o-{i}" for i in range(120, 130))


def test_unknown_ids_are_not_an_error(solution, table):
    seed(table, 3)
    assert solution.lambda_handler({"order_ids": ["o-1", "nope"]}, None) == {"deleted": 2}
    assert remaining_ids(table) == ["o-0", "o-2"]


def test_no_ids(solution, table):
    seed(table, 2)
    assert solution.lambda_handler({"order_ids": []}, None) == {"deleted": 0}
    assert remaining_ids(table) == ["o-0", "o-1"]
