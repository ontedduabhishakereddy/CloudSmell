from conftest import put_sales


# Store IDs include the test's namespace: moto's GetMetricData does not filter
# by namespace (see docs/emulator-gaps.md), so IDs must not repeat across tests.


def event(namespace, stores):
    return {"namespace": namespace, "metric_name": "OrderValue", "stores": stores}


def test_sums_each_store(solution, namespace):
    a, b, c, other = (f"{namespace}-s-{n}" for n in ("001", "002", "003", "999"))
    put_sales(namespace, {a: [10.0, 2.5], b: [7.0], other: [100.0]})
    result = solution.lambda_handler(event(namespace, [a, b, c]), None)
    assert result == {"totals": {a: 12.5, b: 7.0, c: 0.0}}


def test_many_stores(solution, namespace):
    sales = {f"{namespace}-s-{i:03d}": [float(i), 1.0] for i in range(150)}
    put_sales(namespace, sales)
    result = solution.lambda_handler(event(namespace, list(sales)), None)
    assert result == {"totals": {s: sum(v) for s, v in sales.items()}}


def test_no_stores(solution, namespace):
    assert solution.lambda_handler(event(namespace, []), None) == {"totals": {}}
