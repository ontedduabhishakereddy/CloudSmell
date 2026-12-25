"""Web API for Phases 2 and 3 (api/bench_routes.py, api/guard_routes.py).

Runs real benchmark jobs on moto; the LLM is a stub. Skipped without fastapi.
"""

import hashlib
import time
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

import api.bench_routes as br  # noqa: E402
from api.app import app  # noqa: E402

from test_fixer import BATCHED, StubLLM  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
client = TestClient(app)
GOLDEN001 = (ROOT / "bench/tasks/task001/golden/handler.py").read_text()
NAIVE001 = (ROOT / "tests/fixtures/naive/task001/handler.py").read_text()


def _wait(job, timeout=180):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        j = client.get(f"/api/jobs/{job['id']}").json()
        if j["status"] in ("done", "failed"):
            return j
        time.sleep(0.3)
    raise AssertionError(f"job {job['id']} did not finish")


def _start(path, body):
    r = client.post(path, json=body)
    assert r.status_code == 202, r.text
    return _wait(r.json())


def _repo_digest():
    files = sorted((ROOT / "bench/tasks").rglob("*.py")) + sorted((ROOT / "tests/fixtures/naive").rglob("*.py"))
    return hashlib.sha256(b"".join(p.read_bytes() for p in files)).hexdigest()


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    monkeypatch.setattr(br, "MODEL_RUNS_DIR", tmp_path / "model-runs")


def test_tasks():
    tasks = client.get("/api/tasks").json()["tasks"]
    assert [t["id"] for t in tasks] == [f"{i:03d}" for i in range(1, 26)]
    assert set(tasks[0]["solutions"]) == {"golden", "naive", "starter"}
    t = client.get("/api/tasks/1").json()
    assert t["prompt"].startswith("# Task 001")
    assert "lambda_handler" in t["files"]["golden"] and t["files"]["naive"]
    assert "test_task001.py" in t["tests"]
    assert client.get("/api/tasks/999").status_code == 404
    assert client.get("/api/tasks/..%2f..").status_code == 404


def test_run_golden_and_custom_without_touching_repo():
    before = _repo_digest()
    j = _start("/api/jobs/run", {"task": "001", "solution": {"kind": "golden"}, "repeat": 2, "emulator": "moto"})
    assert j["status"] == "done", j
    r = j["result"]
    assert r["tests"]["pass"] and r["api_calls"]["total"] == 5 and r["api_calls"]["stable"]
    assert r["solution"] == "Golden solution" and r["smells"]["total"] == 0

    j = _start("/api/jobs/run", {"task": "001", "solution": {"kind": "custom", "code": NAIVE001}, "emulator": "moto"})
    r = j["result"]
    assert r["api_calls"]["total"] == 258 and r["smells"]["by_rule"] == {"CS-001": 1, "CS-004": 1}
    assert all(f["file"] == "handler.py" for f in r["smells"]["findings"])
    assert _repo_digest() == before


def test_oracle_accepts_and_rejects():
    j = _start("/api/jobs/oracle", {"task": "001", "before": {"kind": "naive"}, "after": {"kind": "golden"}, "emulator": "moto"})
    assert j["result"]["accept"] is True and j["result"]["before"]["call_count"] == 258
    j = _start("/api/jobs/oracle", {"task": "001", "before": {"kind": "golden"}, "after": {"kind": "naive"}, "emulator": "moto"})
    assert j["result"]["accept"] is False and "did not decrease" in j["result"]["reason"]


def test_fix_with_stub_llm(monkeypatch):
    monkeypatch.setattr(br, "_make_llm", lambda model: StubLLM(BATCHED))
    before = _repo_digest()
    j = _start("/api/jobs/fix", {"task": "001", "solution": {"kind": "naive"}, "emulator": "moto"})
    r = j["result"]
    assert r["accepted"], r["reason"]
    assert r["evidence"]["before"]["call_count"] == 258 and r["evidence"]["after"]["call_count"] < 258
    assert "batch_get_item" in r["fixed_source"] and r["original_source"] == NAIVE001
    assert r["diff"].startswith("--- a/handler.py") and r["file"] == "handler.py"
    assert any("Asking" in line["message"] for line in j["log"])
    assert _repo_digest() == before


def test_fix_needs_llm_key(monkeypatch):
    # OpenRouter needs its key up front (the Anthropic SDK can also find other
    # credentials, e.g. an `ant auth login` profile, so it reports on first use).
    import dataclasses

    real = br.load_config

    def openrouter_config(root):
        cfg = real(root)
        cfg.llm = dataclasses.replace(cfg.llm, provider="openrouter", model="anthropic/claude-opus-5.5",
                                      api_key_env="OPENROUTER_API_KEY")
        return cfg

    monkeypatch.setattr(br, "load_config", openrouter_config)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    r = client.post("/api/jobs/fix", json={"task": "001", "solution": {"kind": "naive"}, "emulator": "moto"})
    assert r.status_code == 409 and "not set" in r.json()["detail"]


def test_model_run_and_leaderboard(monkeypatch):
    monkeypatch.setattr(br, "_make_llm", lambda model: StubLLM(f"```python\n{GOLDEN001}```"))
    j = _start("/api/jobs/model-run", {"model": "test/stub-model", "tasks": ["001"], "emulator": "moto"})
    assert j["status"] == "done", j
    assert j["result"]["reports"][0]["tests"]["pass"]
    board = client.get("/api/leaderboard").json()
    row = board["models"][0]
    assert row["model"] == "test/stub-model" and row["tests_pass_pct"] == 100.0 and row["avg_api_calls"] == 5
    saved = client.get("/api/model-runs/test/stub-model/001").json()
    assert saved["code"] == GOLDEN001


def test_validation():
    assert client.post("/api/jobs/run", json={"task": "001", "solution": {"kind": "custom", "code": " "}}).status_code == 422
    assert client.post("/api/jobs/run", json={"task": "001", "solution": {"kind": "golden"}, "repeat": 9}).status_code == 422
    assert client.post("/api/jobs/model-run", json={"model": "../x", "tasks": ["001"]}).status_code == 422
    assert client.get("/api/jobs/nope").status_code == 404


def test_localstack_unavailable_falls_back(monkeypatch):
    monkeypatch.setattr(br, "_localstack_problem", lambda: "LOCALSTACK_AUTH_TOKEN is not set")
    r = client.post("/api/jobs/run", json={"task": "001", "solution": {"kind": "golden"}, "emulator": "localstack"})
    assert r.status_code == 409
    assert client.get("/api/emulators").json()["default"] == "moto"


def test_llm_status_hides_key(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-secret-value")
    body = client.get("/api/llm").text
    assert "sk-or-secret-value" not in body and '"key_set":true' in body


def test_guardrails():
    g = client.get("/api/guardrails").json()
    assert g["config"]["enabled_rules"] == ["CS-001", "CS-003", "CS-004"]
    assert "scan --staged" in g["precommit"]["script"]
    assert "pull_request" in g["ci"]["yaml"]
    server = (ROOT / "mcp-server/cloudsmell_mcp/server.py").read_text()
    for tool in g["mcp"]["tools"]:
        assert f"def {tool['name']}(" in server
    assert "sk-or" not in str(g)


def test_guardrails_workflow_security_lists_every_rule():
    ws = client.get("/api/guardrails").json()["workflow_security"]
    assert len(ws["rules"]) == 18 and all(r["docs"] for r in ws["rules"])
    assert ws["files"] and all(f["ok"] for f in ws["files"]), ws["files"]  # our workflows + template pass


def test_guardrails_github_link(monkeypatch):
    from cloudsmell_polyglot import github

    wf = "on: [push]\njobs:\n  b:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@v2\n"
    seen = {}

    def fake_fetch(repo, token=None, keep=None):
        seen["repo"], seen["keep"] = repo, keep
        return github.Fetched(repo, "abc1234", [(".github/workflows/ci.yml", wf)])

    monkeypatch.setattr(github, "fetch", fake_fetch)
    monkeypatch.setattr(github, "repo_info", lambda repo: None)  # no network
    r = client.post("/api/guardrails/github", json={"url": "https://github.com/o/r/tree/main/src"}).json()
    assert seen["repo"].subpath is None and seen["keep"](".github/workflows/x.yml")
    assert r["target"]["commit"] == "abc1234"
    rules = {i["rule_id"] for i in r["workflows"][0]["issues"]}
    assert {"GHA-001", "GHA-002", "GHA-005", "GHA-006", "GHA-015"} <= rules
    assert {i["rule_id"] for i in r["repository"]} == {"GHA-017", "GHA-018"}
    assert r["summary"]["errors"] >= 2 and r["files"][".github/workflows/ci.yml"] == wf
    assert client.post("/api/guardrails/github", json={"url": "not a url"}).status_code == 422
