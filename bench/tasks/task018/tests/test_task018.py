from conftest import create_streams


def test_lists_streams_with_prefix(solution, logs, group):
    create_streams(logs, group, ["web-b", "web-a", "worker-a"])
    assert solution.lambda_handler({"log_group": group, "prefix": "web-"}, None) == {"streams": ["web-a", "web-b"], "count": 2}


def test_more_than_one_page(solution, logs, group):
    # CloudWatch Logs returns at most 50 log streams per call.
    names = [f"web-{i:03d}" for i in range(120)]
    create_streams(logs, group, names + ["worker-1", "worker-2"])
    assert solution.lambda_handler({"log_group": group, "prefix": "web-"}, None) == {"streams": names, "count": 120}


def test_no_matching_streams(solution, logs, group):
    create_streams(logs, group, ["worker-a"])
    assert solution.lambda_handler({"log_group": group, "prefix": "web-"}, None) == {"streams": [], "count": 0}
