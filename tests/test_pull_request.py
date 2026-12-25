"""Phase 3: commit, push and pull request (oracle/pull_request.py, api/pr_routes.py)
against an in-memory fake of the GitHub REST API."""

import time
import urllib.parse

import pytest
from fastapi.testclient import TestClient

import api.pr_routes as pr_routes
from api.app import app
from api.jobs import jobs
from oracle.pull_request import (
    PR_CREATED_MESSAGE, PR_MANUAL_MESSAGE, PUSHED_MESSAGE,
    GitHubAPIError, PublishRequest, manual_steps, prepare, publish,
)

SHA = "6dbd8c1" + "0" * 33
TREE = "t" * 40


class FakeGitHub:
    """Just enough of the GitHub REST API for prepare() and publish()."""

    def __init__(self, user="arjun", repos=None, branches=None, fail=None, scopes="repo"):
        self.user = user
        self.scopes = scopes
        self.repos = repos or {}
        self.branches = branches or {}          # (repo, branch) -> sha
        self.fail = fail or {}                  # (method, path prefix) -> (status, message)
        self.calls = []
        self.created = {}

    def request(self, method, path, body=None):
        self.calls.append((method, path, body))
        for (m, prefix), (status, message) in self.fail.items():
            if m == method and path.startswith(prefix):
                raise GitHubAPIError(status, message)
        parts = path.split("?")[0].strip("/").split("/")
        if path == "/user":
            return {"login": self.user}, ({} if self.scopes is None else {"X-OAuth-Scopes": self.scopes})
        repo = "/".join(parts[1:3]) if parts[0] == "repos" else None
        rest = parts[3:]
        if repo not in self.repos:
            raise GitHubAPIError(404, "HTTP 404: Not Found")
        info = self.repos[repo]
        if not rest:
            return info, {}
        if rest[0] == "commits" and len(rest) == 2:
            if SHA.startswith(rest[1]) and info.get("has_commit", True):
                return {"sha": SHA}, {}
            raise GitHubAPIError(422, "HTTP 422: No commit found")
        if rest[0] == "compare":
            return {"ahead_by": info.get("ahead_by", 0)}, {}
        if rest[0] == "branches":
            if (repo, urllib.parse.unquote(rest[1])) in self.branches:
                return {"name": rest[1]}, {}
            raise GitHubAPIError(404, "HTTP 404: Branch not found")
        if rest[:3] == ["git", "ref", "heads"]:
            name = urllib.parse.unquote("/".join(rest[3:]))
            if (repo, name) in self.branches:
                return {"ref": f"refs/heads/{name}"}, {}
            raise GitHubAPIError(404, "HTTP 404: Not Found")
        if rest[:2] == ["git", "commits"] and method == "GET":
            return {"sha": SHA, "tree": {"sha": TREE}}, {}
        if rest[:2] == ["git", "trees"] and method == "GET":
            return {"tree": [{"path": "bin/run.py", "mode": "100755", "type": "blob"},
                             {"path": "api/cart.ts", "mode": "100644", "type": "blob"}]}, {}
        if rest[:2] == ["git", "trees"] and method == "POST":
            self.created["tree"] = body
            return {"sha": "n" * 40}, {}
        if rest[:2] == ["git", "commits"] and method == "POST":
            self.created["commit"] = body
            return {"sha": "c" * 40}, {}
        if rest[:2] == ["git", "refs"] and method == "POST":
            self.created["ref"] = body
            return {"ref": body["ref"]}, {}
        if rest == ["pulls"] and method == "POST":
            self.created["pr"] = body
            return {"number": 7, "html_url": f"https://github.com/{repo}/pull/7"}, {}
        raise AssertionError(f"unexpected call {method} {path}")


def repo(full, push=True, fork=False, parent=None, **extra):
    info = {"full_name": full, "html_url": f"https://github.com/{full}", "default_branch": "main",
            "permissions": {"push": push}, "fork": fork, **extra}
    if parent:
        info["parent"] = {"full_name": parent, "default_branch": "develop"}
    return info


def fix_result(owner="arjun", name="okk", fork=False):
    return {
        "done": True,
        "repository": {"owner": owner, "repo": name, "commit": "6dbd8c1", "fork": fork},
        "files": [
            {"path": "api/cart.ts", "fixed": "export const x = 1;\n", "status": "fixed"},
            {"path": "bin/run.py", "fixed": "print('ok')\n", "status": "fixed"},
            {"path": "api/legacy.ts", "fixed": None, "status": "failed"},
        ],
        "issues": [
            {"file": "api/cart.ts", "line": 25, "rule_id": "CS-004", "message": "New DynamoDB client created inside Lambda handler 'handler'", "status": "fixed"},
            {"file": "bin/run.py", "line": 3, "rule_id": "CS-001", "message": "S3 put_object called inside for-loop", "status": "fixed"},
            {"file": "api/legacy.ts", "line": 9, "rule_id": "CS-003", "message": "S3 ListObjectsV2Command called without pagination", "status": "not_fixed", "reason": "syntax errors"},
        ],
    }


# -- prepare --------------------------------------------------------------------------

def test_prepare_own_repository():
    gh = FakeGitHub(repos={"arjun/okk": repo("arjun/okk")})
    plan = prepare(gh, fix_result())
    assert plan.ready, plan.errors
    assert (plan.mode, plan.head_repo, plan.base_repo, plan.base_branch, plan.commit) == ("same-repo", "arjun/okk", "arjun/okk", "main", SHA)
    assert plan.user == "arjun" and plan.token_scopes == "repo"
    assert plan.files == ["api/cart.ts", "bin/run.py"]
    assert any("not a fork" in w for w in plan.warnings)
    s = plan.suggested
    assert s["branch"].startswith("cloudcostguard/fix-cloud-smells-")
    assert s["commit_message"].startswith("Fix 2 cloud cost smells (CS-001, CS-004)")
    assert "- api/cart.ts: CS-004 New DynamoDB client" in s["commit_message"]
    assert "## Not fixed" in s["pr_body"] and "api/legacy.ts" in s["pr_body"]
    assert not any(m == "POST" for m, _, _ in gh.calls)  # prepare never writes


def test_prepare_fork_of_the_scanned_repository():
    gh = FakeGitHub(repos={"me/shop": repo("me/shop", fork=True, parent="acme/shop"), "acme/shop": repo("acme/shop", push=False)})
    plan = prepare(gh, fix_result("acme", "shop"), fork_url="https://github.com/me/shop")
    assert plan.ready, plan.errors
    assert (plan.mode, plan.head_repo, plan.base_repo, plan.base_branch) == ("fork", "me/shop", "acme/shop", "develop")


def test_prepare_warns_when_target_branch_moved():
    gh = FakeGitHub(repos={"arjun/okk": repo("arjun/okk", ahead_by=3)})
    assert any("3 new commit(s)" in w for w in prepare(gh, fix_result()).warnings)


@pytest.mark.parametrize("gh,result,fork_url,message", [
    (FakeGitHub(fail={("GET", "/user"): (401, "HTTP 401: Bad credentials")}), fix_result(), None, "token was not accepted"),
    (FakeGitHub(repos={"arjun/okk": repo("arjun/okk", push=False)}), fix_result(), None, "cannot push to arjun/okk. Fork it"),
    (FakeGitHub(repos={"me/other": repo("me/other", fork=True, parent="someone/else")}), fix_result(), "https://github.com/me/other", "but the code you fixed came from arjun/okk"),
    (FakeGitHub(repos={"me/okk": repo("me/okk", fork=True, parent="arjun/okk", has_commit=False)}), fix_result(), "https://github.com/me/okk", "Sync your fork"),
    (FakeGitHub(), {**fix_result(), "repository": None}, None, "did not come from a GitHub repository scan"),
    (FakeGitHub(), fix_result(), "https://gitlab.com/me/okk", "not a GitHub repository URL"),
])
def test_prepare_explains_what_is_wrong(gh, result, fork_url, message):
    plan = prepare(gh, result, fork_url)
    assert not plan.ready
    assert message in " ".join(plan.errors)


# -- publish --------------------------------------------------------------------------

def request(**kw):
    base = dict(head_repo="arjun/okk", base_repo="arjun/okk", base_branch="main", commit=SHA,
                branch="cloudcostguard/fix-1", commit_message="Fix 2 smells", pr_title="Fix smells", pr_body="Body")
    return PublishRequest(**{**base, **kw})


FILES = {"api/cart.ts": "export const x = 1;\n", "bin/run.py": "print('ok')\n"}


def test_publish_commits_pushes_and_opens_pr():
    gh = FakeGitHub(repos={"arjun/okk": repo("arjun/okk")}, branches={("arjun/okk", "main"): SHA})
    seen = []
    state = publish(gh, request(), FILES, on_update=lambda s, m: seen.append(m))
    assert state.done and not state.error
    assert [s["status"] for s in state.steps] == ["done", "done", "done", "done"]
    assert (state.message, state.pr_message) == (PUSHED_MESSAGE, PR_CREATED_MESSAGE)
    assert state.pr_url == "https://github.com/arjun/okk/pull/7"
    # One commit on top of the scanned commit, keeping the executable bit of bin/run.py.
    assert gh.created["tree"]["base_tree"] == TREE
    assert {e["path"]: e["mode"] for e in gh.created["tree"]["tree"]} == {"api/cart.ts": "100644", "bin/run.py": "100755"}
    assert gh.created["commit"] == {"message": "Fix 2 smells", "tree": "n" * 40, "parents": [SHA]}
    assert gh.created["ref"] == {"ref": "refs/heads/cloudcostguard/fix-1", "sha": "c" * 40}
    assert gh.created["pr"] == {"title": "Fix smells", "body": "Body", "head": "cloudcostguard/fix-1", "base": "main"}
    # The branch is created only after the commit exists.
    posts = [p for m, p, _ in gh.calls if m == "POST"]
    assert posts == ["/repos/arjun/okk/git/trees", "/repos/arjun/okk/git/commits", "/repos/arjun/okk/git/refs", "/repos/arjun/okk/pulls"]
    assert "Branch pushed" in seen


def test_publish_from_a_fork_targets_the_parent():
    gh = FakeGitHub(repos={"me/shop": repo("me/shop", fork=True, parent="acme/shop"), "acme/shop": repo("acme/shop")},
                    branches={("acme/shop", "develop"): SHA})
    state = publish(gh, request(head_repo="me/shop", base_repo="acme/shop", base_branch="develop"), FILES)
    assert state.pr_message == PR_CREATED_MESSAGE
    pr = gh.created["pr"]
    assert (pr["head"], pr["head_repo"], pr["base"], pr["maintainer_can_modify"]) == ("me:cloudcostguard/fix-1", "me/shop", "develop", True)
    assert [p for m, p, _ in gh.calls if m == "POST"][-1] == "/repos/acme/shop/pulls"


def test_existing_branch_stops_before_anything_is_written():
    gh = FakeGitHub(repos={"arjun/okk": repo("arjun/okk")},
                    branches={("arjun/okk", "main"): SHA, ("arjun/okk", "cloudcostguard/fix-1"): SHA})
    state = publish(gh, request(), FILES)
    assert state.error and "already exists" in state.error and not state.pushed
    assert state.steps[0]["status"] == "failed" and state.steps[1]["status"] == "pending"
    assert not any(m == "POST" for m, _, _ in gh.calls)


@pytest.mark.parametrize("branch", ["main", "bad..name", "/x", "x/", "has space", "x.lock"])
def test_invalid_or_target_branch_names_are_refused(branch):
    gh = FakeGitHub(repos={"arjun/okk": repo("arjun/okk")}, branches={("arjun/okk", "main"): SHA})
    state = publish(gh, request(branch=branch), FILES)
    assert state.error and not any(m == "POST" for m, _, _ in gh.calls)


def test_pr_failure_falls_back_to_manual_steps():
    gh = FakeGitHub(repos={"me/shop": repo("me/shop", fork=True, parent="acme/shop"), "acme/shop": repo("acme/shop")},
                    branches={("acme/shop", "develop"): SHA},
                    fail={("POST", "/repos/acme/shop/pulls"): (403, "HTTP 403: Resource not accessible by personal access token")})
    state = publish(gh, request(head_repo="me/shop", base_repo="acme/shop", base_branch="develop"), FILES)
    assert state.pushed and state.message == PUSHED_MESSAGE and not state.error
    assert state.pr_message == PR_MANUAL_MESSAGE and state.pr_url is None
    assert state.steps[3]["status"] == "manual"
    m = state.manual
    assert m["compare_url"].startswith("https://github.com/acme/shop/compare/develop...me:shop:cloudcostguard%2Ffix-1?expand=1&title=Fix+smells")
    assert (m["head"], m["base"]) == ("me:cloudcostguard/fix-1", "acme/shop:develop")
    assert "403" in m["reason"] and len(m["steps"]) == 4


def test_create_pr_off_gives_manual_steps():
    gh = FakeGitHub(repos={"arjun/okk": repo("arjun/okk")}, branches={("arjun/okk", "main"): SHA})
    state = publish(gh, request(create_pr=False), FILES)
    assert state.steps[3]["status"] == "skipped" and state.pr_message == PR_MANUAL_MESSAGE
    assert "pr" not in gh.created


def test_long_pr_body_is_not_put_in_the_link():
    m = manual_steps(request(pr_body="x" * 5000))
    assert "body=" not in m["compare_url"] and m["body"] == "x" * 5000


# -- API ------------------------------------------------------------------------------

client = TestClient(app)


@pytest.fixture
def fix_job():
    job = jobs.submit("autofix", "Fix all · test", {}, lambda j: fix_result())
    for _ in range(100):
        if job.status == "done":
            return job.id
        time.sleep(0.02)
    raise AssertionError("fake fix job did not finish")


@pytest.fixture
def fake_api(monkeypatch):
    gh = FakeGitHub(repos={"arjun/okk": repo("arjun/okk")}, branches={("arjun/okk", "main"): SHA})
    tokens = []

    def make(token):
        tokens.append(token)
        return gh

    monkeypatch.setattr(pr_routes, "GitHubAPI", make)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    return gh, tokens


def _wait(job_id):
    for _ in range(200):
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("done", "failed"):
            return job
        time.sleep(0.02)
    raise AssertionError("publish job did not finish")


BODY = {"branch": "cloudcostguard/fix-1", "commit_message": "Fix 2 smells", "pr_title": "Fix smells", "pr_body": "Body"}


def test_api_prepare_and_publish(fix_job, fake_api):
    gh, tokens = fake_api
    plan = client.post("/api/pr/prepare", json={"fix_job_id": fix_job, "token": "ghp_secret123"}).json()
    assert plan["ready"] and plan["head_repo"] == "arjun/okk"
    r = client.post("/api/pr/publish", json={"fix_job_id": fix_job, "token": "ghp_secret123", "approved": True, **BODY})
    assert r.status_code == 202, r.text
    job = _wait(r.json()["id"])
    assert job["status"] == "done" and job["kind"] == "publish"
    assert job["result"]["pr_url"] == "https://github.com/arjun/okk/pull/7"
    assert job["result"]["files"] == ["api/cart.ts", "bin/run.py"]
    assert tokens == ["ghp_secret123", "ghp_secret123"]
    assert "ghp_secret123" not in str(job)  # the token is never stored in the job


def test_api_publish_requires_explicit_approval(fix_job, fake_api):
    gh, _ = fake_api
    r = client.post("/api/pr/publish", json={"fix_job_id": fix_job, "token": "t", "approved": False, **BODY})
    assert r.status_code == 400 and "approval" in r.json()["detail"]
    assert gh.calls == []


def test_api_needs_a_token(fix_job, fake_api):
    r = client.post("/api/pr/prepare", json={"fix_job_id": fix_job})
    assert r.status_code == 400 and "GitHub token is required" in r.json()["detail"]
    assert client.get("/api/pr/config").json() == {"server_token": False}


def test_api_failed_publish_reports_the_failed_step(fix_job, fake_api):
    gh, _ = fake_api
    gh.branches[("arjun/okk", "cloudcostguard/fix-1")] = SHA
    job = _wait(client.post("/api/pr/publish", json={"fix_job_id": fix_job, "token": "t", "approved": True, **BODY}).json()["id"])
    assert job["status"] == "failed" and "already exists" in job["error"]
    assert job["result"]["steps"][0]["status"] == "failed"


def test_api_unknown_fix_job(fake_api):
    r = client.post("/api/pr/prepare", json={"fix_job_id": "nope", "token": "t"})
    assert r.status_code == 404


@pytest.mark.parametrize("scopes", ["", "read:user, gist"])
def test_prepare_rejects_classic_token_without_repo_scope(scopes):
    gh = FakeGitHub(repos={"arjun/okk": repo("arjun/okk")}, scopes=scopes)
    plan = prepare(gh, fix_result())
    assert not plan.ready and "'repo' scope" in plan.errors[0]


@pytest.mark.parametrize("scopes", ["public_repo", "repo, workflow", None])  # None = fine-grained token
def test_prepare_accepts_write_scopes_and_fine_grained_tokens(scopes):
    gh = FakeGitHub(repos={"arjun/okk": repo("arjun/okk")}, scopes=scopes)
    assert prepare(gh, fix_result()).ready
