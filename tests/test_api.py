"""Web API (api/app.py). Needs the 'api' extra (fastapi, httpx); skipped otherwise."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from api.app import app  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
client = TestClient(app)

BAD = """import boto3

def lambda_handler(event, context):
    s3 = boto3.client("s3")
    for o in event["orders"]:
        s3.put_object(Bucket="b", Key=o["id"], Body="x")
"""


def _sample(sample_id):
    samples = client.get("/api/samples").json()["samples"]
    return next(s for s in samples if s["id"] == sample_id)


def _cli_findings(sample_id):
    out = subprocess.run([sys.executable, "-m", "cloudsmell_polyglot.cli", "scan", f"examples/{sample_id}"],
                         cwd=ROOT, capture_output=True, text=True)
    return [(f["rule_id"], Path(f["file"]).name, f["line"]) for f in json.loads(out.stdout)["findings"]]


def test_health():
    r = client.get("/api/health").json()
    assert r["status"] == "ok" and ".py" in r["languages"]


def test_rules_list_and_detail():
    rules = client.get("/api/rules").json()["rules"]
    ids = {r["id"]: r for r in rules}
    assert {"CS-001", "CS-003", "CS-004"} <= {i for i, r in ids.items() if r["status"] == "active"}
    assert ids["CS-002"]["status"] == "planned"
    cs1 = client.get("/api/rules/cs-001").json()
    assert cs1["examples"]["bad"] and cs1["examples"]["good"] and cs1["fix_hint"]
    assert "CodeGuru" in cs1["mapping"]["markdown"]
    assert cs1["mapping"]["summary"]["prior_detector"]
    assert client.get("/api/rules/CS-999").status_code == 404


@pytest.mark.parametrize("sample_id", ["bad_app", "good_app"])
def test_sample_scan_matches_cli(sample_id):
    files = _sample(sample_id)["files"]
    r = client.post("/api/scan", json={"files": files}).json()
    api = [(f["rule_id"], Path(f["file"]).name, f["line"]) for f in r["findings"]]
    assert sorted(api) == sorted(_cli_findings(sample_id))
    assert r["summary"]["blocked"] == (sample_id == "bad_app")
    assert r["summary"]["exit_code"] == (1 if sample_id == "bad_app" else 0)


def test_scan_pasted_code():
    r = client.post("/api/scan", json={"files": [{"path": "handler.py", "content": BAD}]}).json()
    assert {f["rule_id"] for f in r["findings"]} == {"CS-001", "CS-004"}
    assert r["summary"] == {"files_scanned": 1, "errors": 2, "warnings": 0, "total": 2, "waived": 0,
                            "blocked": True, "exit_code": 1}
    assert r["waived"] == [] and r["waivers"] == [] and r["has_config"] is False


def test_scan_applies_waiver_file_at_the_root():
    waivers = ("waivers:\n  - file: handler.py\n    rule: CS-004\n    reason: one-off script\n"
               "  - file: other/*.py\n    rule: '*'\n    reason: not ours\n")
    files = [{"path": "handler.py", "content": BAD}, {"path": "cloudcostguard-waivers.yml", "content": waivers},
             {"path": ".cloudcostguard.yml", "content": "waivers:\n  - cloudcostguard-waivers.yml\n"}]
    r = client.post("/api/scan", json={"files": files}).json()
    assert [f["rule_id"] for f in r["findings"]] == ["CS-001"]
    assert [(f["rule_id"], f["reason"], f["waiver"]) for f in r["waived"]] == [("CS-004", "one-off script", 0)]
    assert r["summary"]["total"] == 1 and r["summary"]["waived"] == 1 and r["summary"]["errors"] == 1
    assert r["has_config"] is True
    assert r["skipped"] == []  # project files are not reported as unsupported
    assert len(r["waivers"]) == 2


def test_scan_rejects_waiver_without_reason():
    files = [{"path": "handler.py", "content": BAD},
             {"path": "cloudcostguard-waivers.yml", "content": "waivers:\n  - file: handler.py\n    rule: CS-004\n"}]
    r = client.post("/api/scan", json={"files": files})
    assert r.status_code == 422 and "needs a 'reason'" in r.json()["detail"]


def test_scan_skips_unparseable_and_unsupported():
    r = client.post("/api/scan", json={"files": [
        {"path": "broken.py", "content": "def x(:\n"},
        {"path": "notes.txt", "content": "hello"},
    ]}).json()
    assert r["summary"]["files_scanned"] == 0
    assert {s["path"] for s in r["skipped"]} == {"broken.py", "notes.txt"}


def test_paths_are_labels_only():
    r = client.post("/api/scan", json={"files": [{"path": "../../etc/handler.py", "content": BAD}]}).json()
    assert r["scanned"] == ["etc/handler.py"]


def test_limits():
    assert client.post("/api/scan", json={"files": []}).status_code == 422
    big = "x = 1\n" * 200_000
    assert client.post("/api/scan", json={"files": [{"path": "a.py", "content": big}]}).status_code == 413
    dup = [{"path": "a.py", "content": BAD}] * 2
    assert client.post("/api/scan", json={"files": dup}).status_code == 422
