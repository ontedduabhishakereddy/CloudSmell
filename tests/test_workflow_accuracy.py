"""The labelled workflow set behind the GitHub Actions scan accuracy."""

from bench.workflow_accuracy import measure
from cloudsmell_polyglot.workflow_audit import RULES


def test_every_rule_has_a_labelled_example():
    assert set(measure()["by_rule"]) == set(RULES)


def test_labelled_set_has_no_false_alarms_or_misses():
    r = measure()
    assert r["false_positive_list"] == [] and r["false_negative_list"] == []
