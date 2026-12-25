from conftest import subscribe


def test_lists_email_subscribers(solution, sns, topic):
    subscribe(sns, topic, emails=["b@x.com", "a@x.com"], sms=["+15550100"])
    assert solution.lambda_handler({"topic_arn": topic}, None) == {"emails": ["a@x.com", "b@x.com"], "count": 2}


def test_more_than_one_page(solution, sns, topic):
    # SNS returns at most 100 subscriptions per call.
    emails = [f"user{i:03d}@x.com" for i in range(130)]
    subscribe(sns, topic, emails=emails, sms=["+15550100", "+15550101"])
    assert solution.lambda_handler({"topic_arn": topic}, None) == {"emails": emails, "count": 130}


def test_no_email_subscribers(solution, sns, topic):
    subscribe(sns, topic, sms=["+15550100"])
    assert solution.lambda_handler({"topic_arn": topic}, None) == {"emails": [], "count": 0}
