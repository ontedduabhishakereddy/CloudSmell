def lines(n):
    return [f"2026-11-19T10:{i // 60 % 60:02d}:{i % 60:02d}Z GET /item/{i} 200" for i in range(n)]


def test_ships_lines(solution, delivered):
    sent = lines(3)
    assert solution.lambda_handler({"lines": sent}, None) == {"shipped": 3}
    assert delivered() == sorted(sent)


def test_ships_many_lines(solution, delivered):
    sent = lines(800)
    assert solution.lambda_handler({"lines": sent}, None) == {"shipped": 800}
    assert delivered() == sorted(sent)


def test_no_lines(solution, delivered):
    assert solution.lambda_handler({"lines": []}, None) == {"shipped": 0}
    assert delivered() == []
