from conftest import create_stream, make_events, read_stream, stream_exists


def expected(events):
    return sorted((e["timestamp"], e["message"]) for e in events)


def test_writes_events_in_order(solution, stream):
    events = make_events(3)
    assert solution.lambda_handler({"stream": stream, "events": events}, None) == {"written": 3}
    assert read_stream(stream) == expected(events)


def test_writes_many_events(solution, stream):
    events = make_events(600)
    assert solution.lambda_handler({"stream": stream, "events": events}, None) == {"written": 600}
    assert read_stream(stream) == expected(events)


def test_existing_stream(solution, stream):
    create_stream(stream)
    events = make_events(2)
    assert solution.lambda_handler({"stream": stream, "events": events}, None) == {"written": 2}
    assert read_stream(stream) == expected(events)


def test_no_events(solution, stream):
    assert solution.lambda_handler({"stream": stream, "events": []}, None) == {"written": 0}
    assert not stream_exists(stream)
