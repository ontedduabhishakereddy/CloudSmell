from conftest import start


def test_lists_executions(solution, sfn, machine):
    start(sfn, machine, ["order-b", "order-a"])
    assert solution.lambda_handler({"state_machine_arn": machine}, None) == {"executions": ["order-a", "order-b"], "count": 2}


def test_more_than_one_page(solution, sfn, machine):
    # Step Functions returns at most 100 executions per call.
    names = [f"order-{i:03d}" for i in range(130)]
    start(sfn, machine, names)
    assert solution.lambda_handler({"state_machine_arn": machine}, None) == {"executions": names, "count": 130}


def test_no_executions(solution, sfn, machine):
    assert solution.lambda_handler({"state_machine_arn": machine}, None) == {"executions": [], "count": 0}
