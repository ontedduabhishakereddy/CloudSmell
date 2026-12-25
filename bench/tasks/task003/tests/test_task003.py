from conftest import receive_all


def orders(n):
    return [{"order_id": f"o-{i}", "customer": f"c-{i % 5}", "amount": f"{i}.50"} for i in range(n)]


def by_id(items):
    return sorted(items, key=lambda o: o["order_id"])


def test_sends_every_order(solution, queue):
    sent = orders(3)
    assert solution.lambda_handler({"orders": sent}, None) == {"sent": 3}
    assert by_id(receive_all(queue)) == by_id(sent)


def test_sends_many_orders(solution, queue):
    sent = orders(125)
    assert solution.lambda_handler({"orders": sent}, None) == {"sent": 125}
    assert by_id(receive_all(queue)) == by_id(sent)


def test_no_orders(solution, queue):
    assert solution.lambda_handler({"orders": []}, None) == {"sent": 0}
    assert receive_all(queue) == []
