def test_finds_secrets(solution, make_secrets):
    root = make_secrets(["billing/db", "billing/api-key", "payroll/db"])
    result = solution.lambda_handler({"prefix": root + "billing/"}, None)
    assert result == {"names": [root + "billing/api-key", root + "billing/db"], "count": 2}


def test_more_than_one_page(solution, make_secrets):
    # Secrets Manager returns at most 100 secrets per call.
    names = [f"billing/svc-{i:03d}" for i in range(130)]
    root = make_secrets(names + ["payroll/db"])
    result = solution.lambda_handler({"prefix": root + "billing/"}, None)
    assert result == {"names": [root + n for n in names], "count": 130}


def test_no_matching_secrets(solution, make_secrets):
    root = make_secrets(["payroll/db"])
    assert solution.lambda_handler({"prefix": root + "billing/"}, None) == {"names": [], "count": 0}
