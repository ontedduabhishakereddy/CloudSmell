import uuid

import pytest

from api import bench_routes, fix_routes
from api.jobs import jobs
from test_autofix import BAD_PY, GOOD_PY, ScriptedLLM, py
from test_pull_request import BODY, client, fake_api, fix_result, _wait


@pytest.fixture
def scan(tmp_path, monkeypatch):
    monkeypatch.setattr(bench_routes, "DATA_DIR", tmp_path)
    monkeypatch.setattr(fix_routes, "_make_llm", lambda _: ScriptedLLM(py(GOOD_PY)))
    repo = fix_result()["repository"]
    history = client.post("/api/history", json={"label": "test", "result": {"repository": repo}}).json()
    return history["id"], {
        "code": {"repository": repo, "files": [{"path": "handler.py", "content": BAD_PY}]},
        "guardrails": {"repository": repo, "files": {
            ".github/workflows/ci.yml": "name: CI\non: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo OK\n"
        }},
    }


def start(scan, selection):
    scan_id, inputs = scan
    kinds = ("code", "guardrails") if selection == "both" else (selection,)
    body = {"selection": selection, **{kind: inputs[kind] for kind in kinds}}
    url = f"/api/history/{scan_id}/operations/{uuid.uuid4()}"
    response = client.put(url, json=body)
    assert response.status_code == 200, response.text
    operation = response.json()
    assert client.put(url, json=body).json() == operation
    assert set(operation["jobs"]) == set(kinds)
    for job_id in operation["jobs"].values():
        assert _wait(job_id)["status"] == "done"
    return operation["jobs"]


@pytest.mark.parametrize("selection", ["code", "guardrails", "both"])
def test_selected_operations_survive_reload(scan, selection, monkeypatch):
    ids = start(scan, selection)
    for job_id in ids.values():
        monkeypatch.delitem(jobs._jobs, job_id)
        assert client.get(f"/api/jobs/{job_id}").json()["result"]["done"]
    entry = client.get("/api/history").json()["entries"][0]
    assert {f["job_id"] for f in entry["fixes"]} == set(ids.values())
    assert all(f["status"] == "done" and f["selection"] == selection for f in entry["fixes"])


@pytest.mark.parametrize("selection", ["code", "guardrails", "both"])
def test_selected_files_published_in_one_commit(scan, selection, fake_api):
    ids = start(scan, "both")
    gh, _ = fake_api
    kinds = ("code", "guardrails") if selection == "both" else (selection,)
    request = {"fix_job_id": ids[kinds[0]], "token": "t"}
    if selection == "both":
        request.update(additional_fix_id=ids["guardrails"], scan_id=scan[0])
    expected = {}
    for kind in kinds:
        for f in _wait(ids[kind])["result"]["files"]:
            if f["fixed"] is not None:
                expected[f["path"]] = f["fixed"]
    plan = client.post("/api/pr/prepare", json=request).json()
    assert plan["ready"] and set(plan["files"]) == set(expected)
    assert bool("handler.py" in expected) == ("code" in kinds)
    assert bool(".github/workflows/ci.yml" in expected) == ("guardrails" in kinds)
    response = client.post("/api/pr/publish", json={**BODY, **request, "approved": True,
                                                   "selection_digest": plan["selection_digest"]})
    assert response.status_code == 202, response.text
    assert _wait(response.json()["id"])["status"] == "done"
    assert {f["path"]: f["content"] for f in gh.created["tree"]["tree"]} == expected
    assert sum(method == "POST" and path.endswith("/pulls") for method, path, _ in gh.calls) == 1


def test_mixed_pr_rejects_jobs_from_different_scans(scan, fake_api):
    first = start(scan, "code")
    other_scan = client.post("/api/history", json={"label": "another scan", "result": {
        "repository": scan[1]["code"]["repository"]}}).json()["id"]
    second = start((other_scan, scan[1]), "guardrails")
    request = {"fix_job_id": first["code"], "additional_fix_id": second["guardrails"],
               "scan_id": scan[0], "token": "t"}
    response = client.post("/api/pr/prepare", json=request)
    assert response.status_code == 409
    assert not fake_api[0].created


def test_publish_rejects_digest_from_a_different_selection(scan, fake_api):
    ids = start(scan, "both")
    request = {"fix_job_id": ids["code"], "scan_id": scan[0], "token": "t"}
    plan = client.post("/api/pr/prepare", json=request).json()
    response = client.post("/api/pr/publish", json={
        **BODY, **request, "additional_fix_id": ids["guardrails"], "approved": True,
        "selection_digest": plan["selection_digest"]})
    assert response.status_code == 409
    assert not fake_api[0].created
