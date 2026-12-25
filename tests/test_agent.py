"""The agent (client spec "AI Agent", Dec 9 2026): knowledge cards, reliability, redaction,
audit trail, verification, fix report, the /api/agent routes and `cloudsmell agent`."""

import json
import textwrap
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.app import app
from cloudsmell_polyglot.cli import main as cli_main
from cloudsmell_polyglot.config import VerifyConfig
from oracle.agent import core, knowledge, reliability, verify
from oracle.agent.audit import AuditLog
from oracle.agent.redact import redact, restore

EX = Path(__file__).resolve().parents[1] / "examples"
FILES = [{"path": "ts_bad_app/handler.ts", "content": (EX / "ts_bad_app" / "handler.ts").read_text()},
         {"path": "ts_bad_app/ordersRepo.ts", "content": (EX / "ts_bad_app" / "ordersRepo.ts").read_text()}]
client = TestClient(app)


def finding(rule, message, file="app.py", line=5):
    return {"rule_id": rule, "file": file, "line": line, "message": message, "severity": "error"}


# ---------------------------------------------------------------- knowledge

def test_cs001_card_names_the_batch_api_and_its_limit():
    c = knowledge.card(finding("CS-001", "DynamoDB GetItemCommand called inside a loop (N+1 API calls)", "a.ts"))
    assert "BatchGetItem" in c["remediation"]["action"] and c["remediation"]["batch"]["limit"] == 100
    assert any("UnprocessedKeys" in s for s in c["remediation"]["steps"])
    assert c["remediation"]["batch"]["docs"].startswith("https://docs.aws.amazon.com/")
    assert set(c["rationale"]["impact"]) == {"cost", "latency", "throttling", "reliability"}
    assert "No dollar figure" in c["production_impact"]["disclaimer"]
    assert c["finding"]["evidence"]["source"].startswith("static rule (no AI)")


def test_cs001_without_a_batch_api_does_not_promise_fewer_requests():
    c = knowledge.card(finding("CS-001", "Azure Blob Storage upload called inside for...of loop", "a.ts"))
    assert "no batch form" in c["remediation"]["action"]
    assert any("cannot drop" in e for e in c["production_impact"]["expected"])
    assert not any("Batch APIs" in r for r in c["production_impact"]["risks"])


def test_cs003_pagination_advice_matches_the_cloud():
    aws = knowledge.card(finding("CS-003", "DynamoDB ScanCommand called without pagination; only the first page of "
                                           "results is read", "a.ts"))
    assert "paginateScan" in json.dumps(aws["remediation"])
    assert "cost" in aws["rationale"]["impact"]


def test_test_code_is_flagged_as_low_impact():
    c = knowledge.card(finding("CS-004", "boto3.client('s3') created inside function", "tests/test_app.py"))
    assert c["finding"]["evidence"]["test_code"] and c["rationale"]["test_code_note"]


def test_card_includes_the_code_around_the_line():
    src = "a\nb\nc\nd\ne\nf\ng\n"
    c = knowledge.card(finding("CS-004", "x", line=4), src)
    snip = c["finding"]["evidence"]["snippet"]
    assert snip["line"] == 4 and [ln["n"] for ln in snip["lines"]] == list(range(1, 8))


# ---------------------------------------------------------------- reliability

def test_reliability_figures_come_with_their_method():
    det = reliability.detection("CS-001", "src/app.py")
    if not det.get("available"):
        pytest.skip("labelled real-repository data not installed")
    m = det[det["best"]]
    assert m["denominator"] > 0 and m["method"] and m["source"] and m["percent"] == pytest.approx(
        round(100 * m["numerator"] / m["denominator"], 1))
    fix = reliability.fix_quality("CS-001", "src/app.py")
    if fix.get("available"):
        assert fix["tests_pass"]["method"] and fix["model"]


def test_test_paths_and_languages():
    assert reliability.is_test_path("pkg/tests/test_x.py") and reliability.is_test_path("src/foo.test.ts")
    assert not reliability.is_test_path("src/app.py")
    assert reliability.language_of("A.cs") == "csharp" and reliability.language_of("x.md") is None


# ---------------------------------------------------------------- redaction

@pytest.mark.parametrize("secret", [
    "AKIA" + "ABCDEFGHIJKLMNOP",
    "ghp_" + "a1" * 18,
    "sk-" + "Ab3" * 12,
    "DefaultEndpointsProtocol=https;AccountName=acct;AccountKey=" + "Zm9v" * 10 + "==;EndpointSuffix=core.windows.net",
    "-----BEGIN RSA PRIVATE KEY-----\nMIIabc\n-----END RSA PRIVATE KEY-----",
])
def test_secrets_are_replaced_and_restored(secret):
    text = f'key = "{secret}"\nprint(key)\n'
    r = redact(text)
    assert secret not in r.text and r.kinds
    assert restore(r.text, r) == text


def test_env_lookups_and_placeholders_are_kept():
    text = 'password = os.environ["DB_PASSWORD"]\ntoken = "<your-token>"\n'
    assert redact(text).text == text


# ---------------------------------------------------------------- audit

def test_audit_log_records_and_filters(tmp_path):
    log = AuditLog(tmp_path / "a.jsonl")
    log.record("recommendation", analysis="a-1", file="x.py", line=3, rule_id="CS-001")
    log.record("fix_proposed", analysis="a-1", file="x.py", line=3, rule_id="CS-001", model="m", prompt_version="p",
               fix_job="j1", diff="+" * 30_000)
    log.record("approval", analysis="a-2", action="start_fix")
    assert [e["event"] for e in log.entries(analysis="a-1")] == ["fix_proposed", "recommendation"]  # newest first
    e = log.entries(fix_job="j1")[0]
    assert e["model"] == "m" and e["prompt_version"] == "p" and e["knowledge_version"] and e["at"]
    assert len(e["detail"]["diff"]) < 21_000  # long diffs are cut
    assert log.seen("a-1") and not log.seen("a-3")


# ---------------------------------------------------------------- verification

def test_overall_status():
    ok = verify.check("rescan", "passed", "gone")
    assert verify.overall([ok, verify.check("tests", "not_run", "x")])["status"] == "not_verified"
    assert verify.overall([ok, verify.check("tests", "passed", "x")])["status"] == "passed"
    assert verify.overall([ok, verify.check("tests", "failed", "x")])["status"] == "failed"


def test_verify_local_without_a_test_command():
    checks = verify.verify_local(Path("."), {}, VerifyConfig())
    assert checks[0]["status"] == "not_run" and "verify.test_command" in checks[0]["summary"]


BAD = textwrap.dedent('''\
    import boto3

    _ddb = boto3.client("dynamodb", region_name="us-east-1")


    def get_all(ids):
        out = []
        for i in ids:
            out.append(_ddb.get_item(TableName="t", Key={"id": {"S": i}})["Item"])
        return out
''')
GOOD = textwrap.dedent('''\
    import boto3

    _ddb = boto3.client("dynamodb", region_name="us-east-1")


    def get_all(ids):
        found = {}
        for start in range(0, len(ids), 100):
            keys = [{"id": {"S": i}} for i in ids[start:start + 100]]
            resp = _ddb.batch_get_item(RequestItems={"t": {"Keys": keys}})
            for item in resp["Responses"]["t"]:
                found[item["id"]["S"]] = item
        return [found[i] for i in ids]
''')
BROKEN = GOOD.replace("return [found[i] for i in ids]", "return list(found.values())[:1]")
TEST = textwrap.dedent('''\
    import os
    os.environ.setdefault("AWS_ACCESS_KEY_ID", "testing")
    os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "testing")
    import boto3
    from moto import mock_aws


    @mock_aws
    def test_get_all():
        import app
        ddb = boto3.client("dynamodb", region_name="us-east-1")
        ddb.create_table(TableName="t", KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}],
                         AttributeDefinitions=[{"AttributeName": "id", "AttributeType": "S"}],
                         BillingMode="PAY_PER_REQUEST")
        ids = [str(n) for n in range(30)]
        for i in ids:
            ddb.put_item(TableName="t", Item={"id": {"S": i}})
        assert [x["id"]["S"] for x in app.get_all(ids)] == ids
''')


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    (root / "tests").mkdir(parents=True)
    (root / "app.py").write_text(BAD)
    (root / "tests" / "test_app.py").write_text(TEST)
    (root / "tests" / "conftest.py").write_text("import sys, pathlib\nsys.path.insert(0, str(pathlib.Path(__file__).parents[1]))\n")
    (root / ".cloudcostguard.yml").write_text("waivers:\n  - cloudcostguard-waivers.yml\n"
                                              "verify:\n  test_command: pytest -q tests\n  timeout: 120\n")
    (root / "cloudcostguard-waivers.yml").write_text(
        "waivers:\n- file: tests/*\n  rule: '*'\n  reason: test setup data\n")
    return root


def test_verify_local_runs_tests_and_counts_calls(repo):
    cfg = VerifyConfig(test_command="pytest -q tests", timeout=120)
    checks = {c["name"]: c for c in verify.verify_local(repo, {"app.py": GOOD}, cfg)}
    assert checks["tests"]["status"] == "passed", checks["tests"]
    assert (checks["api_calls"]["before"], checks["api_calls"]["after"]) == (30, 1)
    broken = {c["name"]: c for c in verify.verify_local(repo, {"app.py": BROKEN}, cfg)}
    assert broken["tests"]["status"] == "failed"
    assert (repo / "app.py").read_text() == BAD  # the repository itself is never changed


# ---------------------------------------------------------------- core: analysis and fix report

def test_analyze_records_recommendations_once(tmp_path):
    scan = client.post("/api/scan", json={"files": FILES}).json()
    files = {f["path"]: f["content"] for f in FILES}
    log = AuditLog(tmp_path / "a.jsonl")
    a = core.analyze(files, scan, audit=log)
    assert a["flow"] == core.FLOW and len(a["cards"]) == scan["summary"]["total"]
    assert [c["id"] for c in a["cards"]][:2] == ["F1", "F2"]
    core.analyze(files, scan, audit=log)
    assert len(log.entries(event="recommendation")) == len(a["cards"])
    assert core.analyze(files, scan)["id"] == a["id"]  # same files and waivers, same analysis id


def test_fix_report_explains_each_issue():
    from oracle.autofix import fix_all
    from tests.test_autofix import BAD_PY, GOOD_PY, ScriptedLLM, py
    state = fix_all({"handler.py": BAD_PY}, ScriptedLLM("EXPLAIN CS-001 line 15: batched the writes.\n" + py(GOOD_PY)))
    report = core.fix_report({**state.to_dict(), "model": "m", "prompt_version": "p"})
    assert report["flow"] == ["Finding", "SOT", "What to Fix", "Results"]
    item = next(i for i in report["items"] if i["rule_id"] == "CS-001")
    assert item["status"] == "fixed" and "@@ " in item["diff"]
    assert item["explanation"]["expected_change"] and "rationale" in item
    v = report["files"]["handler.py"]
    assert v["status"] == "not_verified"  # website: re-scan only, tests never run on the server
    assert {c["name"] for c in v["checks"]} >= {"rescan", "tests"}
    assert report["summary"]["not_verified"] == 1


# ---------------------------------------------------------------- API

def test_api_analyze_and_overview():
    r = client.post("/api/agent/analyze", json={"files": FILES})
    assert r.status_code == 200
    body = r.json()
    assert body["cards"] and body["detection_source"].startswith("Static rules")
    o = client.get("/api/agent/overview").json()
    assert {"scope", "llm_data", "reliability", "flow", "approval"} <= set(o)
    assert any("merge" in a for a in o["approval"])


def test_api_approve_and_audit(_isolated_audit_log):
    client.post("/api/agent/analyze", json={"files": FILES})
    r = client.post("/api/agent/approve", json={"action": "commit_pr", "fix_job": "abc", "surface": "chat"})
    assert r.status_code == 200
    entries = client.get("/api/agent/audit", params={"event": "approval"}).json()["entries"]
    assert entries[0]["detail"]["action"] == "commit_pr" and entries[0]["detail"]["surface"] == "chat"
    assert client.get("/api/agent/audit", params={"event": "recommendation"}).json()["count"] > 0


def test_api_fix_report_unknown_job():
    assert client.get("/api/agent/fix/0000000/report").status_code == 404


def test_saved_fix_report_gets_current_accuracy(monkeypatch):
    from api import agent_routes
    old = {"label": "Scan accuracy", "numerator": None, "denominator": None, "percent": None, "formula": None,
           "text": "Not measured yet: no hand-labelled set of real workflow findings exists."}
    saved = {"done": True, "kind": "guardrails", "agent_report": {"items": [
        {"kind": "guardrail", "rule_id": "GHA-006", "file": ".github/workflows/ci.yml", "remediation": {"auto": True},
         "accuracy": {"scan": [old], "fix": [], "metrics": []}}]}}
    monkeypatch.setattr(agent_routes, "load_result", lambda job_id: saved)
    item = client.get("/api/agent/fix/abcdef1/report").json()["items"][0]
    assert item["accuracy"]["scan"][0]["formula"]  # a number now, not "not measured"


# ---------------------------------------------------------------- CLI

def test_cli_explain(repo, capsys):
    assert cli_main(["agent", "explain", str(repo)]) == 0
    out = capsys.readouterr().out
    assert "F1  app.py:9  CS-001" in out and "What to fix:" in out and "BatchGetItem" in out
    assert (repo / ".cloudcostguard" / "audit.jsonl").is_file()
    assert cli_main(["agent", "explain", str(repo), "--finding", "F9"]) == 2


def test_cli_fix_asks_first(repo, capsys, monkeypatch):
    import oracle.llm
    monkeypatch.setattr(oracle.llm, "make_llm", lambda cfg: pytest.fail("the LLM must not be called"))
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert cli_main(["agent", "fix", str(repo)]) == 0
    assert "nothing was sent" in capsys.readouterr().out


def test_cli_fix_verifies_writes_patch_and_applies(repo, capsys, monkeypatch):
    import oracle.llm
    from tests.test_autofix import ScriptedLLM
    llm = ScriptedLLM("EXPLAIN CS-001 line 9: one BatchGetItem per 100 ids.\n```python\n" + GOOD + "```")
    monkeypatch.setattr(oracle.llm, "make_llm", lambda cfg: llm)
    code = cli_main(["agent", "fix", str(repo), "--yes", "--apply", "--quiet"])
    out = capsys.readouterr().out
    assert code == 0, out
    assert "Proposed diff:" in out and "batch_get_item" in out
    assert "PASSED" in out and "30 before → 1 after" in out
    assert (repo / "app.py").read_text() == GOOD
    assert list((repo / ".cloudcostguard").glob("fix-*.patch"))
    events = [e["event"] for e in AuditLog(repo / ".cloudcostguard" / "audit.jsonl").entries()]
    assert {"recommendation", "approval", "fix_proposed", "verification"} <= set(events)
    assert "Nothing was committed or pushed" in out


def test_cli_overview(capsys):
    assert cli_main(["agent", "overview"]) == 0
    assert "What is sent to the LLM" in capsys.readouterr().out


# ---------------------------------------------------------------- MCP

def test_mcp_analyze_verify_and_explain(repo, monkeypatch):
    server = pytest.importorskip("cloudsmell_mcp.server")
    monkeypatch.setenv("CLOUDSMELL_WORKSPACE", str(repo))
    a = server.cloudsmell_analyze()
    assert [c["rule_id"] for c in a["cards"]] == ["CS-001"] and a["cards"][0]["remediation"]["action"]
    assert server.cloudsmell_analyze(finding_id="F9")["cards"] == []
    good = server.cloudsmell_verify_fix({"app.py": GOOD})
    v = good["files"]["app.py"]
    assert v["status"] == "passed" and good["written"] is False
    assert any(c["name"] == "api_calls" and c["after"] == 1 for c in v["checks"])
    assert (repo / "app.py").read_text() == BAD
    bad = server.cloudsmell_verify_fix({"app.py": "def broken(:\n"})["files"]["app.py"]
    assert bad["status"] == "failed"
    assert "error" in server.cloudsmell_verify_fix({"../x.py": "x"})
    assert server.cloudsmell_explain("cs-001")["risks"]
    assert "error" in server.cloudsmell_explain("CS-999")
