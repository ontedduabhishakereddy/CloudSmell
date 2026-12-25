STATUSES = ["paid", "packed", "shipped", "delivered"]


def notifications(n):
    return [{"order_id": f"o-{i}", "status": STATUSES[i % 4]} for i in range(n)]


def by_id(items):
    return sorted(items, key=lambda o: o["order_id"])


def test_publishes_every_notification(solution, delivered):
    sent = notifications(3)
    assert solution.lambda_handler({"notifications": sent}, None) == {"published": 3}
    assert by_id(delivered()) == by_id(sent)


def test_publishes_many_notifications(solution, delivered):
    sent = notifications(45)
    assert solution.lambda_handler({"notifications": sent}, None) == {"published": 45}
    assert by_id(delivered()) == by_id(sent)


def test_no_notifications(solution, delivered):
    assert solution.lambda_handler({"notifications": []}, None) == {"published": 0}
    assert delivered() == []
