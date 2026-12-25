from conftest import put_params


def test_loads_config(solution, ssm, root):
    put_params(ssm, {
        f"{root}/shop/prod/db/host": "db.internal",
        f"{root}/shop/prod/db/port": "5432",
        f"{root}/shop/prod/feature_flags": "checkout_v2",
        f"{root}/shop/staging/db/host": "db.staging",
    })
    result = solution.lambda_handler({"path": f"{root}/shop/prod"}, None)
    assert result == {"config": {"db/host": "db.internal", "db/port": "5432", "feature_flags": "checkout_v2"}}


def test_loads_more_than_one_page(solution, ssm, root):
    # SSM returns at most 10 parameters per get_parameters_by_path call.
    params = {f"{root}/shop/prod/service{i % 4}/key{i:02d}": f"value-{i}" for i in range(35)}
    put_params(ssm, params)
    result = solution.lambda_handler({"path": f"{root}/shop/prod"}, None)
    assert result == {"config": {name[len(f"{root}/shop/prod/"):]: v for name, v in params.items()}}


def test_decrypts_secure_strings(solution, ssm, root):
    secret = f"{root}/shop/prod/db/password"
    put_params(ssm, {secret: "s3cr3t", f"{root}/shop/prod/db/user": "app"}, secure={secret})
    result = solution.lambda_handler({"path": f"{root}/shop/prod"}, None)
    assert result == {"config": {"db/password": "s3cr3t", "db/user": "app"}}


def test_empty_path(solution, ssm, root):
    put_params(ssm, {f"{root}/shop/staging/x": "1"})
    assert solution.lambda_handler({"path": f"{root}/shop/prod"}, None) == {"config": {}}
