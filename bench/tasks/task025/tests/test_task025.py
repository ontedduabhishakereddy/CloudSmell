from conftest import put_params, remaining


def test_deletes_parameters(solution, ssm, root):
    names = [f"{root}/shop/prod/{n}" for n in ("old_flag", "legacy_url", "keep_me")]
    put_params(ssm, names)
    assert solution.lambda_handler({"names": names[:2]}, None) == {"deleted": names[:2], "missing": []}
    assert remaining(ssm, root) == [names[2]]


def test_many_parameters_and_missing_names(solution, ssm, root):
    names = [f"{root}/shop/prod/flag_{i:02d}" for i in range(35)]
    put_params(ssm, names)
    request = names[:20] + [f"{root}/nope/a"] + names[20:30] + [f"{root}/nope/b"]
    result = solution.lambda_handler({"names": request}, None)
    assert result == {"deleted": names[:30], "missing": [f"{root}/nope/a", f"{root}/nope/b"]}
    assert remaining(ssm, root) == names[30:]


def test_no_names(solution, ssm, root):
    put_params(ssm, [f"{root}/x"])
    assert solution.lambda_handler({"names": []}, None) == {"deleted": [], "missing": []}
    assert remaining(ssm, root) == [f"{root}/x"]
