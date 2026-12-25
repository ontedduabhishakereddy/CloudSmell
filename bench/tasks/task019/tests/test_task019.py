def test_loads_flags(solution, make_flags):
    flags = make_flags({"checkout_v2": "on", "new_search": "off", "dark_mode": "on"})
    assert solution.lambda_handler({"names": list(flags)}, None) == {"flags": flags, "missing": []}


def test_reports_missing_flags(solution, make_flags):
    flags = make_flags({f"flag_{i:02d}": str(i % 2) for i in range(25)})
    names = list(flags)
    request = names[:12] + ["/nope/one"] + names[12:] + ["/nope/two"]
    assert solution.lambda_handler({"names": request}, None) == {"flags": flags, "missing": ["/nope/one", "/nope/two"]}


def test_no_names(solution, make_flags):
    assert solution.lambda_handler({"names": []}, None) == {"flags": {}, "missing": []}
