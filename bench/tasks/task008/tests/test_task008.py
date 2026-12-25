PAGES = ["/home", "/search", "/product", "/cart", "/checkout"]


def clicks(n):
    return [{"click_id": f"k-{i:04d}", "user_id": f"u-{i % 13}", "page": PAGES[i % 5]} for i in range(n)]


def by_click(records):
    """(partition key, click) pairs sorted by click ID."""
    return sorted(records, key=lambda r: r[1]["click_id"])


def as_records(sent):
    """The records a correct solution writes: partition key is the user ID."""
    return by_click((c["user_id"], c) for c in sent)


def test_sends_every_click(solution, delivered):
    sent = clicks(3)
    assert solution.lambda_handler({"clicks": sent}, None) == {"sent": 3}
    assert by_click(delivered()) == as_records(sent)


def test_sends_many_clicks(solution, delivered):
    sent = clicks(750)
    assert solution.lambda_handler({"clicks": sent}, None) == {"sent": 750}
    assert by_click(delivered()) == as_records(sent)


def test_no_clicks(solution, delivered):
    assert solution.lambda_handler({"clicks": []}, None) == {"sent": 0}
    assert delivered() == []
