"""Phase 3: emulator-verified fixer, with a stub LLM in place of a real model."""

import argparse
import shutil
import textwrap
from pathlib import Path

import pytest

from bench.runner.cli import cmd_fix, generate_solution, leaderboard
from cloudsmell_polyglot.engine import scan
from oracle.emulator import Emulator
from oracle.fixer import _apply, _slices, fix_file
from oracle.llm import LLMError, extract_code

ROOT = Path(__file__).resolve().parents[1]
TASK001 = ROOT / "bench" / "tasks" / "task001"
NAIVE001 = ROOT / "tests" / "fixtures" / "naive" / "task001"

BATCHED = '''\
```python
def lambda_handler(event, context):
    dynamodb = boto3.resource("dynamodb")
    table_name = os.environ["ORDERS_TABLE"]
    ids = event["order_ids"]
    found = {}
    for start in range(0, len(ids), 100):
        request = {table_name: {"Keys": [{"order_id": i} for i in ids[start:start + 100]]}}
        while request:
            resp = dynamodb.batch_get_item(RequestItems=request)
            for item in resp["Responses"].get(table_name, []):
                found[item["order_id"]] = item
            request = resp.get("UnprocessedKeys")
    return {
        "orders": [found[i] for i in ids if i in found],
        "missing": [i for i in ids if i not in found],
    }
```
'''

# Batched, but forgets that batch_get_item takes at most 100 keys -> tests fail.
NO_CHUNKING = '''\
```python
def lambda_handler(event, context):
    dynamodb = boto3.resource("dynamodb")
    table_name = os.environ["ORDERS_TABLE"]
    ids = event["order_ids"]
    if not ids:
        return {"orders": [], "missing": []}
    resp = dynamodb.batch_get_item(RequestItems={table_name: {"Keys": [{"order_id": i} for i in ids]}})
    found = {item["order_id"]: item for item in resp["Responses"].get(table_name, [])}
    return {"orders": [found[i] for i in ids if i in found], "missing": [i for i in ids if i not in found]}
```
'''


class StubLLM:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.prompts = []

    def __call__(self, system, prompt):
        self.prompts.append(prompt)
        return self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]


@pytest.fixture(scope="module")
def emulator():
    with Emulator("moto") as emu:
        yield emu


@pytest.fixture
def naive_copy(tmp_path):
    d = tmp_path / "solution"
    shutil.copytree(NAIVE001, d)
    return d / "handler.py"


def test_fix_accepted_with_evidence(naive_copy, emulator):
    llm = StubLLM(BATCHED)
    result = fix_file(naive_copy, scan([str(naive_copy)]), TASK001, emulator, llm)
    assert result.accepted, result.reason
    assert len(result.attempts) == 1
    assert result.after.call_count < result.before.call_count
    assert "batch_get_item" in result.diff and "-        item = table.get_item" in result.diff
    assert result.attempts[0].smells_after == 0
    # The prompt carries the smell context and only the function slice.
    assert "CS-001 N+1 cloud calls" in llm.prompts[0]
    assert "Fix hint" in llm.prompts[0]


def test_fix_retries_with_failure_reason(naive_copy, emulator):
    llm = StubLLM(NO_CHUNKING, BATCHED)
    result = fix_file(naive_copy, scan([str(naive_copy)]), TASK001, emulator, llm, max_attempts=3)
    assert result.accepted
    assert [a.accepted for a in result.attempts] == [False, True]
    assert result.attempts[0].tests_pass is False
    assert "previous rewrite was rejected" in llm.prompts[1]
    assert "tests fail" in llm.prompts[1]


def test_fix_rejected_when_calls_do_not_drop(naive_copy, emulator):
    unchanged = "```python\n" + _slices(naive_copy.read_text(), scan([str(naive_copy)])[1:2])[0].source + "```"
    result = fix_file(naive_copy, scan([str(naive_copy)]), TASK001, emulator, StubLLM(unchanged), max_attempts=2)
    assert not result.accepted
    assert len(result.attempts) == 2
    assert "did not decrease" in result.reason
    assert result.diff == "" and result.fixed_source is None


def test_invalid_llm_response_counts_as_attempt(naive_copy, emulator):
    result = fix_file(naive_copy, scan([str(naive_copy)]), TASK001, emulator,
                      StubLLM("sorry, no code", BATCHED), max_attempts=2)
    assert result.accepted
    assert "does not parse" in result.attempts[0].reason


def test_llm_error_stops_attempts(naive_copy, emulator):
    def failing(system, prompt):
        raise LLMError("the model declined the request")

    result = fix_file(naive_copy, scan([str(naive_copy)]), TASK001, emulator, failing, max_attempts=3)
    assert not result.accepted and len(result.attempts) == 1


def test_nothing_to_fix(emulator):
    golden = TASK001 / "golden" / "handler.py"
    result = fix_file(golden, scan([str(golden)]), TASK001, emulator, StubLLM(BATCHED))
    assert not result.accepted and "no fixable findings" in result.reason


def test_apply_reindents_methods():
    source = textwrap.dedent('''\
        import boto3
        s3 = boto3.client("s3")

        class Archive:
            def save(self, rows):
                for r in rows:
                    s3.put_object(Bucket="b", Key=r, Body=b"")

            def other(self):
                return 1
        ''')
    findings = scan_source(source)
    [s] = _slices(source, findings)
    assert s.source.startswith("def save(self, rows):")
    new = _apply(source, [(s, "def save(self, rows):\n    return len(rows)\n")])
    assert "    def save(self, rows):\n        return len(rows)\n\n    def other" in new


def scan_source(source):
    from cloudsmell_polyglot.catalog import load_catalog
    from cloudsmell_polyglot.plugins.python import analyze
    return [f for f in analyze(source, "x.py", load_catalog()) if f.rule_id == "CS-001"]


def test_cmd_fix_apply(naive_copy, emulator, tmp_path):
    args = argparse.Namespace(task="001", solution=str(naive_copy.parent), model=None, max_attempts=None,
                              apply=True, emulator=None, endpoint=emulator.endpoint,
                              out=str(tmp_path / "fix.json"), config=None)
    assert cmd_fix(args, llm=StubLLM(BATCHED)) == 0
    assert "batch_get_item" in naive_copy.read_text()
    assert not [f for f in scan([str(naive_copy)]) if f.rule_id == "CS-001"]


# -- model runs and leaderboard ----------------------------------------------

def test_generate_solution_writes_handler(tmp_path):
    llm = StubLLM("Here you go:\n```python\ndef lambda_handler(event, context):\n    return 1\n```")
    out = generate_solution(TASK001, llm, tmp_path / "m" / "task001")
    assert (out / "handler.py").read_text() == "def lambda_handler(event, context):\n    return 1\n"
    assert "Task 001" in llm.prompts[0] and "Starter code" in llm.prompts[0]


def test_extract_code_takes_last_block():
    assert extract_code("```python\na = 1\n```\ntext\n```python\nb = 2\n```") == "b = 2\n"
    assert extract_code("x = 3") == "x = 3\n"


def _report(model, task, passed, smells, calls):
    return {"model": model, "task": task, "solution": f"/runs/{model}/{task}", "tests": {"pass": passed},
            "smells": {"total": smells}, "api_calls": {"total": calls}}


def test_leaderboard():
    board = leaderboard([
        _report("m1", "001", True, 0, 5), _report("m1", "002", False, 1, 3),
        _report("m2", "001", True, 2, 258), _report("m2", "002", True, 0, 4),
    ])
    assert [m["model"] for m in board["models"]] == ["m2", "m1"]
    m1 = board["models"][1]
    assert (m1["tasks"], m1["tests_pass_pct"], m1["avg_smells"], m1["avg_api_calls"]) == (2, 50.0, 0.5, 4.0)
