"""The worked examples taught to the LLM (oracle/fix_examples.py) must themselves be right:
the scanner finds the smell in the example file, the example answer applies cleanly, and the
result parses with the smell gone and no new smells."""

import pytest

from cloudsmell_polyglot.catalog import load_catalog
from cloudsmell_polyglot.plugins import PLUGINS
from oracle.autofix import _check, _prompt, apply_edits, parse_edits
from oracle.fix_examples import ALL_RULES, EXAMPLES, examples_for

EXT = {"python": ".py", "typescript": ".ts", "java": ".java", "csharp": ".cs"}
RULES = load_catalog()


@pytest.mark.parametrize("key", sorted(EXAMPLES), ids=lambda k: f"{k[0]}-{k[1]}")
def test_example_is_correct(key):
    rule, lang = key
    source, answer = EXAMPLES[key]
    path = "Example" + EXT[lang]
    before = PLUGINS[EXT[lang]](source, path, RULES)
    assert rule in {f.rule_id for f in before}, f"scanner does not find {rule} in the example file"
    edits = parse_edits(answer)
    assert edits, "answer has no SEARCH/REPLACE edits"
    fixed = apply_edits(source, edits)
    after = _check(fixed, path, source, RULES)  # raises if the result does not parse
    assert rule not in {f.rule_id for f in after}, f"{rule} still present after the example fix"
    assert len(after) <= len(before) - 1


def test_every_rule_and_language_has_an_example():
    assert {(r, l) for r in ("CS-001", "CS-003", "CS-004") for l in EXT} == set(EXAMPLES)


def test_only_matching_examples_are_sent():
    # By default only the CS-001 example (measured to help) is sent, for the file's language only.
    text = examples_for("java", {"CS-001", "CS-003"})
    assert "Example (CS-001, java)" in text and "CS-003" not in text and "python" not in text
    assert examples_for("java", {"CS-003", "CS-004"}) == ""
    assert examples_for("python", set()) == ""
    # All rules can still be switched on (e.g. for a weaker model).
    assert "Example (CS-003, java)" in examples_for("java", {"CS-003"}, only=ALL_RULES)


def test_prompt_includes_examples_only_when_enabled():
    src, _ = EXAMPLES[("CS-001", "python")]
    findings = PLUGINS[".py"](src, "h.py", RULES)
    with_ex = _prompt("h.py", src, findings, None)
    without = _prompt("h.py", src, findings, None, examples=False)
    assert "Worked examples" in with_ex and "Worked examples" not in without
    # The whole-file fallback prompt stays short.
    assert "Worked examples" not in _prompt("h.py", src, findings, None, whole_file=True)
