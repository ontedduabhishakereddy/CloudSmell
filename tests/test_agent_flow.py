"""The AI Agent's Finding → SOT → What to Fix → Results for both rule sets, its accuracy lines, and History."""

from __future__ import annotations

import textwrap

from fastapi.testclient import TestClient

from api import bench_routes
from api.app import app
from oracle.agent import accuracy, core, guard, knowledge

client = TestClient(app)

WORKFLOW = textwrap.dedent("""\
    name: ci
    on: [push]
    jobs:
      build:
        runs-on: ubuntu-latest
        steps:
          - uses: actions/checkout@v4
          - run: echo hi
""")


def test_code_card_says_what_and_on_what_basis():
    c = knowledge.card({"rule_id": "CS-001", "file": "app.py", "line": 5, "message": "DynamoDB get_item in a loop",
                        "severity": "error"}, None)
    assert c["kind"] == "code"
    assert c["finding"]["shows"].endswith("in app.py at line 5.")
    assert "not by AI" in c["finding"]["basis"]
    assert c["rationale"]["short_why"] and c["rationale"]["source"].startswith("Rule CS-001")
    assert c["remediation"]["auto"] is True and "LLM" in c["remediation"]["by"]
    acc = c["accuracy"]
    assert acc["scan"] and acc["fix"] and any(m["name"] == "This run" for m in acc["metrics"])


def test_accuracy_lines_are_simple_calculations():
    ln = accuracy.line("Scan accuracy", 72, 113, "x")
    assert ln["percent"] == 63.7 and ln["formula"] == "72 ÷ 113 = 63.7%"
    assert accuracy.line("x", 0, 0, "y")["formula"] is None
    assert accuracy.not_measured("x", "why")["percent"] is None


def test_guardrail_scan_accuracy_comes_from_the_labelled_set():
    from bench.workflow_accuracy import measure
    det = measure()
    acc = accuracy.for_guardrail("GHA-001")
    r = det["by_rule"]["GHA-001"]
    assert acc["scan"][0]["numerator"] == r["true_positives"]
    assert acc["scan"][0]["denominator"] == r["true_positives"] + r["false_positives"]
    assert "labelled" in acc["scan"][0]["label"]
    for ln in acc["fix"]:
        if ln["percent"] is not None:
            assert ln["denominator"] > 0 and ln["formula"]


def test_guardrail_cards_follow_the_same_flow():
    out = guard.analyze({".github/workflows/ci.yml": WORKFLOW})
    cards = out["cards"]
    assert cards and all(c["kind"] == "guardrail" for c in cards)
    assert [c["id"] for c in cards] == [f"G{n}" for n in range(1, len(cards) + 1)]
    c = next(c for c in cards if c["file"] == ".github/workflows/ci.yml")
    assert "not by AI" in c["finding"]["basis"]
    assert c["rationale"]["source_links"]
    assert c["remediation"]["by"] in ("exact rule-based edit (no AI)", "manual change (needs your decision)")
    assert c["production_impact"]["disclaimer"] == guard.DISCLAIMER
    assert c["accuracy"]["scan"][0]["percent"] is not None


def test_api_guardrails_analyze_ignores_other_files():
    r = client.post("/api/agent/guardrails/analyze", json={"files": {".github/workflows/ci.yml": WORKFLOW, "app.py": "x = 1"}})
    assert r.status_code == 200
    assert r.json()["cards"] and all(c["file"] != "app.py" for c in r.json()["cards"])


def test_fix_report_flow_names():
    assert core.FLOW == ["Finding", "SOT", "What to Fix", "Results"]
    rep = guard.fix_report({"files": [], "issues": [], "done": True})
    assert rep["flow"] == core.FLOW and rep["kind"] == "guardrails"


def test_history_save_list_patch_delete(tmp_path, monkeypatch):
    monkeypatch.setattr(bench_routes, "DATA_DIR", tmp_path)
    result = {"summary": {"total": 1, "errors": 1, "warnings": 0, "files_scanned": 1}, "findings": []}
    r = client.post("/api/history", json={"label": "owner/repo", "files": [{"path": "a.py", "content": "x"}], "result": result})
    assert r.status_code == 200
    hid = r.json()["id"]
    entries = client.get("/api/history").json()["entries"]
    assert [e["id"] for e in entries] == [hid] and entries[0]["summary"]["errors"] == 1
    assert client.patch(f"/api/history/{hid}", json={"fix": {"job_id": "abcdef123456", "kind": "code"}}).status_code == 200
    assert client.patch(f"/api/history/{hid}", json={"pr": {"url": "https://github.com/o/r/pull/1", "title": "t",
                                                            "branch": "b", "fix_job_id": "abcdef123456"}}).status_code == 200
    e = client.get("/api/history").json()["entries"][0]
    assert e["fixes"][0]["job_id"] == "abcdef123456" and e["fixes"][0]["done"] is False
    assert e["pr"]["url"].endswith("/pull/1")
    full = client.get(f"/api/history/{hid}").json()
    assert full["files"][0]["path"] == "a.py"
    assert client.delete(f"/api/history/{hid}").status_code == 200
    assert client.get(f"/api/history/{hid}").status_code == 404
    assert client.get("/api/history/..%2F..%2Fetc").status_code == 404
    assert client.get("/api/history/NOT-AN-ID").status_code == 404
