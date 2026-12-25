def test_loads_secrets(solution, make_secrets):
    secrets = make_secrets({"db-password": "pw", "api-key": "k-123", "smtp": "mail"})
    result = solution.lambda_handler({"secret_ids": list(secrets)}, None)
    assert result == {"secrets": secrets, "missing": []}


def test_reports_missing_secrets(solution, make_secrets):
    secrets = make_secrets({"db-password": "pw", "api-key": "k-123"})
    a, b = list(secrets)
    ids = ["nope/one", a, "nope/two", b]
    result = solution.lambda_handler({"secret_ids": ids}, None)
    assert result == {"secrets": secrets, "missing": ["nope/one", "nope/two"]}


def test_loads_many_secrets(solution, make_secrets):
    secrets = make_secrets({f"service-{i:02d}": f"value-{i}" for i in range(45)})
    result = solution.lambda_handler({"secret_ids": list(secrets)}, None)
    assert result == {"secrets": secrets, "missing": []}


def test_no_ids(solution, make_secrets):
    assert solution.lambda_handler({"secret_ids": []}, None) == {"secrets": {}, "missing": []}
