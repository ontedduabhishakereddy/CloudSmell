from conftest import messages_left


def test_deletes_messages(solution, received):
    handles = received(3)
    assert solution.lambda_handler({"receipt_handles": handles}, None) == {"deleted": 3}
    assert messages_left() == 0


def test_deletes_many_messages(solution, received):
    handles = received(45)
    assert solution.lambda_handler({"receipt_handles": handles[:40]}, None) == {"deleted": 40}
    assert messages_left() == 5


def test_no_messages(solution, received):
    received(2)
    assert solution.lambda_handler({"receipt_handles": []}, None) == {"deleted": 0}
    assert messages_left() == 2
