def test_reports_states(solution, fleet):
    fleet_states = fleet(5, stopped=2)
    wanted = list(fleet_states)[1:4]
    result = solution.lambda_handler({"instance_ids": wanted}, None)
    assert result == {"states": {i: fleet_states[i] for i in wanted}}


def test_many_instances(solution, fleet):
    fleet_states = fleet(150, stopped=40)
    fleet(5)  # other instances must not be reported
    assert solution.lambda_handler({"instance_ids": list(fleet_states)}, None) == {"states": fleet_states}


def test_no_ids(solution, fleet):
    fleet(3)
    assert solution.lambda_handler({"instance_ids": []}, None) == {"states": {}}
