"""Automatic fixes for GitHub Actions guardrail findings (cloudsmell_polyglot/workflow_fix.py),
the /api/guardrails/fix job, and its pull request texts. Tag lookups use a fake resolver (no network)."""

import time

import pytest
import yaml

from cloudsmell_polyglot import workflow_audit as wa
from cloudsmell_polyglot import workflow_fix as wf

CHECKOUT_V2 = "a" * 40
CHECKOUT_V7 = "b" * 40
SETUP_V1 = "c" * 40
SETUP_V6 = "d" * 40
OTHER = "e" * 40


def _pkt(line: str) -> bytes:
    data = (line + "\n").encode()
    return f"{len(data) + 4:04x}".encode() + data


def refs_blob(refs: dict[str, str]) -> bytes:
    out = _pkt("# service=git-upload-pack") + b"0000"
    for ref, sha in refs.items():
        out += _pkt(f"{sha} {ref}")
    return out + b"0000"


REFS = {
    "actions/checkout": {"refs/tags/v2": CHECKOUT_V2, "refs/tags/v2.7.0": CHECKOUT_V2,
                         "refs/tags/v7": CHECKOUT_V7, "refs/tags/v7.0.1": CHECKOUT_V7, "refs/heads/main": CHECKOUT_V7},
    "actions/setup-dotnet": {"refs/tags/v1": SETUP_V1, "refs/tags/v6.1.0": SETUP_V6, "refs/tags/v6.2.0-beta": OTHER},
    "acme/tool": {"refs/tags/v0.1": "1" * 40, "refs/tags/v0.1^{}": OTHER},  # annotated tag: peeled commit wins
}
ACTION_YML = {("actions/setup-dotnet", SETUP_V6): "inputs:\n  dotnet-version: {}\n"}


def resolver():
    return wf.RefResolver(token="", fetch_refs=lambda repo: refs_blob(REFS.get(repo, {})),
                          fetch_file=lambda repo, sha, path: ACTION_YML.get((repo, sha)))


BAD = """\
name: Build   # keep this comment

on: [push, pull_request]

jobs:
  build:
    runs-on: ubuntu-latest
    env:
      ACTIONS_ALLOW_UNSECURE_COMMANDS: true
    steps:
    - uses: actions/checkout@v2   # old
    - name: Setup .NET
      uses: actions/setup-dotnet@v1
      with:
        dotnet-version: '8.0.x'
        include-prerelease: true
    - uses: acme/tool@v0.1
    - name: Greet
      run: |
        echo "Title: ${{ github.event.pull_request.title }}"
        jq '.x' '${{ matrix.os }}.json'
"""


def test_parse_refs_peels_annotated_tags():
    refs = wf.parse_refs(refs_blob(REFS["acme/tool"]))
    assert refs["refs/tags/v0.1"] == OTHER


def test_pin_uses_the_most_specific_version_label():
    r = resolver()
    assert r.pin("actions/checkout", "v2") == (CHECKOUT_V2, "v2.7.0")
    assert r.pin("actions/checkout", "main") == (CHECKOUT_V7, "main")
    assert r.latest("actions/setup-dotnet") == ("v6.1.0", SETUP_V6)  # pre-releases are skipped
    with pytest.raises(wf.ResolveError):
        r.pin("actions/checkout", "v99")


def test_fix_workflow_fixes_every_automatic_rule_and_keeps_comments():
    new, notes, infos = wf.fix_workflow(BAD, resolver(), 25)
    assert yaml.safe_load(new)["jobs"]["build"]["timeout-minutes"] == 25
    assert {i.rule_id for i in wa.audit_workflow(new)} == set(), wa.audit_workflow(new)
    assert "name: Build   # keep this comment" in new
    assert f"uses: actions/checkout@{CHECKOUT_V7} # v7.0.1" in new  # deprecated v2 upgraded and pinned
    assert f"uses: actions/setup-dotnet@{SETUP_V6} # v6.1.0" in new
    assert f"uses: acme/tool@{OTHER} # v0.1" in new
    assert "ACTIONS_ALLOW_UNSECURE_COMMANDS" not in new and "    env:\n" not in new.split("steps:")[0]
    assert "permissions:\n  contents: read\n\njobs:" in new
    assert "persist-credentials: false" in new
    assert 'echo "Title: ${PULL_REQUEST_TITLE}"' in new and "jq '.x' \"${MATRIX_OS}\"'.json'" in new
    env = yaml.safe_load(new)["jobs"]["build"]["steps"][-1]["env"]
    assert env == {"PULL_REQUEST_TITLE": "${{ github.event.pull_request.title }}", "MATRIX_OS": "${{ matrix.os }}"}
    note = next(n.text for n in infos if "setup-dotnet" in n.match)
    assert "`include-prerelease`" in note and "v6.1.0" in note  # the upgrade drops an input: tell the reviewer


def test_a_job_that_pushes_gets_its_own_write_permission():
    text = BAD.replace('echo "Title', 'git push origin HEAD\n        echo "Title')
    new, notes, infos = wf.fix_workflow(text, resolver(), 30)
    doc = yaml.safe_load(new)
    assert doc["permissions"] == {"contents": "read"}
    assert doc["jobs"]["build"]["permissions"] == {"contents": "write"}
    assert not any(n.rule == "GHA-002" for n in notes)
    assert any(n.rule == "GHA-002" and "`build` (contents: write)" in n.text for n in infos)  # flagged for review
    assert any(n.rule == "GHA-005" for n in notes) and "persist-credentials" not in new
    assert not any(i.rule_id == "GHA-002" for i in wa.audit_workflow(new))


PERM_JOBS = """on: push
jobs:
  sarif:
    runs-on: ubuntu-latest
    steps:
      - uses: github/codeql-action/upload-sarif@v3
  index:
    runs-on: ubuntu-latest
    steps:
      - uses: microsoft/RichCodeNavIndexer@v0.1
        with:
          repo-token: ${{ github.token }}
  stats:
    runs-on: ubuntu-latest
    steps:
      - uses: flowwer-dev/pull-request-stats@master
        with:
          token: ${{ secrets.GITHUB_TOKEN }}
  call:
    uses: ./.github/workflows/release.yml
  plain:
    runs-on: ubuntu-latest
    steps:
      - run: echo hi
"""
CALLED = """on: workflow_call
jobs:
  x:
    runs-on: ubuntu-latest
    permissions:
      contents: write
      packages: write
    steps:
      - run: echo
"""


def test_permissions_are_inferred_per_job_and_reusable_workflows_are_read():
    new, notes, infos = wf._fix_permissions(PERM_JOBS, wf._Ctx(resolver(), 30, 2, {".github/workflows/release.yml": CALLED}))
    doc = yaml.safe_load(new)
    assert doc["permissions"] == {"contents": "read"}
    assert doc["jobs"]["sarif"]["permissions"] == {"actions": "read", "contents": "read", "security-events": "write"}
    assert doc["jobs"]["call"]["permissions"] == {"contents": "write", "packages": "write"}
    assert doc["jobs"]["stats"]["permissions"] == {"contents": "read", "pull-requests": "write"}  # it posts comments
    assert "permissions" not in doc["jobs"]["index"] and "permissions" not in doc["jobs"]["plain"]
    assert not notes
    text = infos[0].text
    assert "`index` (`microsoft/richcodenavindexer`) passes the token only to actions that read" in text and "`sarif` (" in text


@pytest.mark.parametrize("change, why", [
    (("echo hi", "gh api repos/o/r/labels"), "`gh api`"),
    (("microsoft/RichCodeNavIndexer@v0.1", "acme/indexer@v1"), "passes the token to `acme/indexer`"),
    (("    steps:\n      - run: echo hi", "    env:\n      GH_TOKEN: ${{ github.token }}\n    steps:\n      - run: ./publish.sh"),
     "a script in it uses the token"),
    (("./.github/workflows/release.yml", "other/repo/.github/workflows/r.yml@v1"), "other/repo/.github/workflows/r.yml"),
    (("./.github/workflows/release.yml", "./.github/workflows/missing.yml"), "not part of the check"),
])
def test_permissions_are_left_alone_when_a_job_needs_cannot_be_read(change, why):
    text = PERM_JOBS.replace(*change)
    new, notes, infos = wf._fix_permissions(text, wf._Ctx(resolver(), 30, 2, {".github/workflows/release.yml": CALLED}))
    assert new == text and not infos
    assert any(n.rule == "GHA-002" and why in n.text and "fix again" in n.text for n in notes)


def test_timeout_goes_after_runs_on_and_reusable_jobs_are_left_alone():
    text = ("on: push\npermissions: {}\njobs:\n  call:\n    uses: ./.github/workflows/x.yml\n"
            "  b:\n    name: B\n    runs-on: [self-hosted, linux]\n    steps:\n      - run: echo hi\n")
    new, _, _ = wf.fix_workflow(text, resolver(), 30)
    jobs = yaml.safe_load(new)["jobs"]
    assert "timeout-minutes" not in jobs["call"] and jobs["b"]["timeout-minutes"] == 30


@pytest.mark.parametrize("src, want", [
    ("echo '${{ a }}'", 'echo "${A}"'),
    ("echo 'x${{ a }}y'", "echo 'x'\"${A}\"'y'"),
    ("echo \"$(jq '.x' '${{ a }}.json')\"", "echo \"$(jq '.x' \"${A}\"'.json')\""),
    ("echo \"${{ a }}\" # don't", "echo \"${A}\" # don't"),
    ("cat <<EOF\nit's ${{ a }}\nEOF\necho '${{ b }}'", "cat <<EOF\nit's ${A}\nEOF\necho \"${B}\""),
    ("x=`echo '${{ a }}'`", 'x=`echo "${A}"`'),
    ("cat <<'EOF'\n${{ a }}\nEOF", None),  # nothing expands in a quoted heredoc: left for a human
    ("echo 'unclosed ${{ a }}", None),
])
def test_shell_rewrite_keeps_quoting(src, want):
    got = wf._rewrite_posix(src.split("\n"), 0, {"a": "A", "b": "B"})
    assert ("\n".join(got) if got else None) == want


def test_powershell_uses_env_and_skips_single_quotes():
    assert wf._rewrite_pwsh(['Write-Host "${{ a }}"'], 0, {"a": "A"}) == ['Write-Host "${env:A}"']
    assert wf._rewrite_pwsh(["Write-Host '${{ a }}'"], 0, {"a": "A"}) is None


def test_env_names():
    used = {"MATRIX_OS"}
    assert wf._env_name("matrix.os", used) == "MATRIX_OS_2"
    assert wf._env_name("github.head_ref", set()) == "HEAD_REF"
    assert wf._env_name("github.sha", set()) == "SHA"
    assert wf._env_name("steps.partition_version.outputs.partition_version", set()) == "PARTITION_VERSION_PARTITION_VERSION"
    assert wf._env_name("format('{0}', x)", set()) == "VALUE"


def test_dependabot_entry_is_appended_or_created():
    existing = 'version: 2\nupdates:\n  - package-ecosystem: "nuget"\n    directory: "/"\n    schedule:\n      interval: "daily"\n'
    path, text = wf.fix_dependabot({".github/dependabot.yml": existing})
    assert path == ".github/dependabot.yml" and text.startswith(existing.rstrip("\n"))
    assert [u["package-ecosystem"] for u in yaml.safe_load(text)["updates"]] == ["nuget", "github-actions"]
    path, text = wf.fix_dependabot({})
    assert yaml.safe_load(text)["updates"][0]["package-ecosystem"] == "github-actions"


def test_codeowners_owner_validation():
    assert wf.clean_codeowners("@my-org/platform, @alice") == "@my-org/platform @alice"
    assert wf.clean_codeowners("platform team") is None and wf.clean_codeowners("") is None
    path, text = wf.fix_codeowners({}, "@my-org/platform")
    assert path == ".github/CODEOWNERS" and "/.github/workflows/ @my-org/platform" in text
    assert wa._codeowners_cover_workflows(text)


def test_fix_repository_end_to_end():
    files = {".github/workflows/ci.yml": BAD, ".github/workflows/bad.yml": "on: [push\n"}
    updates = []
    state = wf.fix_repository(files, resolver=resolver(), codeowners="@acme/devops",
                              on_update=lambda s, m: updates.append(m))
    d = state.to_dict()
    assert d["kind"] == "guardrails" and d["done"] and updates[-1].startswith("Done:")
    by_file = {f["path"]: f for f in d["files"]}
    assert by_file[".github/workflows/ci.yml"]["status"] == "fixed" and by_file[".github/workflows/ci.yml"]["diff"]
    assert by_file[".github/workflows/bad.yml"]["status"] == "failed"
    assert by_file[".github/dependabot.yml"]["fixed"] and by_file[".github/CODEOWNERS"]["fixed"]
    bad = [i for i in d["issues"] if i["file"] == ".github/workflows/bad.yml"]
    assert bad and all(i["status"] == "not_fixed" and "YAML" in i["reason"] for i in bad)
    check = wf.recheck(files, state)
    assert check["before"]["issues"] > check["after"]["issues"]
    after = {**files, **{f["path"]: f["fixed"] for f in d["files"] if f["fixed"]}}
    assert not wa.audit_repository(after).repository  # Dependabot and CODEOWNERS now in place


def test_manual_rules_get_a_reason():
    text = "on: pull_request_target\npermissions: {}\njobs:\n  b:\n    runs-on: ubuntu-latest\n    timeout-minutes: 5\n    steps:\n      - run: echo\n"
    state = wf.fix_repository({".github/workflows/x.yml": text}, resolver=resolver())
    i = next(i for i in state.issues if i.rule_id == "GHA-003")
    assert i.status == "not_fixed" and "trigger" in i.reason
    i = next(i for i in state.issues if i.rule_id == "GHA-018")
    assert i.status == "not_fixed" and "team" in i.reason


# -- API and pull request texts -------------------------------------------------------

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

import api.guard_routes as guard_routes  # noqa: E402
from api.app import app  # noqa: E402
from oracle import pull_request as prq  # noqa: E402

client = TestClient(app)


def _wait(job_id):
    for _ in range(300):
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("done", "failed"):
            return job
        time.sleep(0.02)
    raise AssertionError("workflow fix job did not finish")


def test_api_fix_job_has_the_fix_all_shape(monkeypatch, tmp_path):
    import api.bench_routes as br
    monkeypatch.setattr(br, "DATA_DIR", tmp_path)
    real = wf.fix_repository
    monkeypatch.setattr(guard_routes.wf, "fix_repository", lambda files, **kw: real(files, resolver=resolver(), **kw))
    repo = {"owner": "arjun", "repo": "okk", "commit": "6dbd8c1", "fork": False}
    r = client.post("/api/guardrails/fix", json={"files": {".github/workflows/ci.yml": BAD, "src/app.py": "x"},
                                                 "repository": repo, "timeout_minutes": 45})
    assert r.status_code == 202, r.text
    job = _wait(r.json()["id"])
    assert job["status"] == "done" and job["kind"] == "autofix", job
    res = job["result"]
    assert res["kind"] == "guardrails" and res["repository"] == repo and res["timeout_minutes"] == 45
    assert res["summary"]["fixed"] > 0 and res["recheck"]["after"]["issues"] < res["recheck"]["before"]["issues"]
    assert [f["path"] for f in res["files"] if f["path"] == "src/app.py"] == []  # only guardrail files are taken
    fixed = next(f for f in res["files"] if f["path"] == ".github/workflows/ci.yml")["fixed"]
    assert "timeout-minutes: 45" in fixed
    zip_r = client.get(f"/api/fix/{job['id']}/download")
    assert zip_r.status_code == 200 and zip_r.headers["content-type"] == "application/zip"

    # Audit trail, like AI fixes: the approval, each proposed edit and each file's verification, tied to the job
    trail = client.get("/api/agent/audit", params={"fix_job": job["id"]}).json()["entries"]
    events = {e["event"] for e in trail}
    assert {"approval", "fix_proposed", "verification"} <= events, events
    edit = next(e for e in trail if e["event"] == "fix_proposed" and e["detail"]["status"] == "fixed")
    assert edit["file"] and edit["line"] and edit["rule_id"].startswith("GHA-") and edit["detail"]["diff"]
    assert edit["provider"] == "rule-based edits (no AI)" and edit["analysis"] == res["analysis"]

    # CODEOWNERS was not given: it can be added afterwards on the Fix page, without a new run
    owners = next(i for i in res["issues"] if i["rule_id"] == "GHA-018")
    assert owners["status"] == "not_fixed"
    before_after = res["recheck"]["after"]["issues"]
    bad = client.post(f"/api/guardrails/fix/{job['id']}/codeowners", json={"codeowners": "the team"})
    assert bad.status_code == 422
    r = client.post(f"/api/guardrails/fix/{job['id']}/codeowners", json={"codeowners": "@acme/platform"})
    assert r.status_code == 200, r.text
    res2 = r.json()
    co = next(f for f in res2["files"] if f["path"].endswith("CODEOWNERS"))
    assert "/.github/workflows/ @acme/platform" in co["fixed"] and co["status"] == "fixed" and "+/.github/workflows/" in co["diff"]
    assert next(i for i in res2["issues"] if i["rule_id"] == "GHA-018")["status"] == "fixed"
    assert res2["summary"]["fixed"] == res["summary"]["fixed"] + 1
    assert res2["recheck"]["after"]["issues"] == before_after - 1
    assert client.get(f"/api/jobs/{job['id']}").json()["result"]["summary"] == res2["summary"]  # the Fix page sees it
    again = client.post(f"/api/guardrails/fix/{job['id']}/codeowners", json={"codeowners": "@acme/platform"})
    assert again.status_code == 422 and "no CODEOWNERS finding" in again.json()["detail"]
    assert client.post("/api/guardrails/fix/abc123/codeowners", json={"codeowners": "@a"}).status_code == 404


def test_api_fix_rejects_bad_input():
    assert client.post("/api/guardrails/fix", json={"files": {"src/a.py": "x"}}).status_code == 422
    r = client.post("/api/guardrails/fix", json={"files": {".github/workflows/a.yml": "on: push\n"}, "codeowners": "the team"})
    assert r.status_code == 422 and "@alice" in r.json()["detail"]
    r = client.post("/api/guardrails/fix", json={"files": {".github/workflows/a.yml": "on: push\n"}, "timeout_minutes": 0})
    assert r.status_code == 422


def test_pull_request_texts_for_workflow_fixes():
    fixed = [{"file": ".github/workflows/ci.yml", "rule_id": "GHA-001", "message": "`actions/checkout@v2` is not pinned", "reason": None},
             {"file": ".github/workflows/ci.yml", "rule_id": "GHA-015", "message": "deprecated", "reason": "upgraded v2 → v7.0.1"}]
    not_fixed = [{"file": ".github/CODEOWNERS", "rule_id": "GHA-018", "message": "no CODEOWNERS file", "reason": "needs a team"}]
    files = [".github/workflows/ci.yml"]
    body = prq.guard_pr_body(fixed, not_fixed, files, {"before": {"issues": 9, "errors": 4}, "after": {"issues": 1, "errors": 0}})
    assert "9 finding(s) before, 1 after" in body and "## Please check" in body and "upgraded v2 → v7.0.1" in body
    assert "## Not fixed" in body and "GHA-018" in body
    assert prq.guard_pr_title(fixed) == "Harden GitHub Actions workflows (2 security findings fixed)"
    assert prq.guard_commit_message(fixed, files).startswith("Harden GitHub Actions workflows: fix 2 guardrail findings")
    assert prq.suggested_branch(kind="guardrails").startswith("cloudcostguard/fix-workflow-security-")


def test_prepare_suggests_workflow_texts():
    from test_pull_request import SHA, FakeGitHub, repo as fake_repo
    gh = FakeGitHub(repos={"arjun/okk": fake_repo("arjun/okk")}, branches={("arjun/okk", "main"): SHA})
    result = {"kind": "guardrails", "repository": {"owner": "arjun", "repo": "okk", "commit": SHA[:7], "fork": False},
              "files": [{"path": ".github/workflows/ci.yml", "fixed": "on: push\n"}],
              "issues": [{"file": ".github/workflows/ci.yml", "rule_id": "GHA-006", "message": "no timeout-minutes",
                          "status": "fixed", "line": 1, "reason": None}]}
    plan = prq.prepare(gh, result)
    assert plan.ready, plan.errors
    assert plan.suggested["pr_title"].startswith("Harden GitHub Actions workflows")
    assert "workflow-security" in plan.suggested["branch"]


def test_api_codeowners_suggestion(monkeypatch, tmp_path):
    import api.bench_routes as br
    monkeypatch.setattr(br, "DATA_DIR", tmp_path)
    from api.fix_routes import save_result
    save_result("abc999", {"kind": "guardrails", "repository": {"owner": "alice", "repo": "app"}})
    save_result("abc998", {"kind": "guardrails", "repository": {"owner": "acme", "repo": "app"}})
    users = {"/users/alice": {"login": "alice", "type": "User"}, "/users/acme": {"login": "acme", "type": "Organization"},
             "/user": {"login": "bob"}}
    monkeypatch.setattr(guard_routes, "_github_get", lambda path, token: users.get(path))
    url = "/api/guardrails/fix/{}/codeowners-suggestion"
    monkeypatch.setenv("GITHUB_TOKEN", "x")
    assert client.get(url.format("abc999")).json() == {"owner": "@alice", "source": "the repository owner"}
    assert client.get(url.format("abc998")).json()["owner"] == "@bob"  # an organisation needs a team: suggest the token's user
    monkeypatch.delenv("GITHUB_TOKEN")
    assert client.get(url.format("abc998")).json() == {"owner": None, "source": None}
    assert client.get(url.format("abc000")).status_code == 404


# ---------- findings removed from the fix by the user (✕ on the website) ----------

TWO_JOBS = """\
on: push
jobs:
  lint:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: make lint
  test:
    runs-on: ubuntu-latest
    steps:
      - run: echo "${{ github.head_ref }}"
"""


def test_skipped_findings_are_left_as_they_are():
    path = ".github/workflows/ci.yml"
    found = {(i.rule_id, i.job): i.line for i in wa.audit_workflow(TWO_JOBS)}
    # Lines are from the original file; the permissions fix inserts lines above the jobs first.
    skip = {(path, found[("GHA-006", "test")], "GHA-006"), (path, found[("GHA-004", "test")], "GHA-004"),
            (path, found[("GHA-005", "lint")], "GHA-005")}
    state = wf.fix_repository({path: TWO_JOBS}, resolver=resolver(), skip=skip)
    listed = {(i.rule_id, i.job) for i in state.issues}
    assert not listed & {("GHA-006", "test"), ("GHA-004", "test"), ("GHA-005", "lint")}
    assert all(i.status == "fixed" for i in state.issues if i.rule_id in ("GHA-006", "GHA-002"))
    after = {(i.rule_id, i.job) for i in wa.audit_workflow(state.files[0].fixed)}
    assert {("GHA-006", "test"), ("GHA-004", "test"), ("GHA-005", "lint")} <= after  # still there
    assert ("GHA-006", "lint") not in after and ("GHA-002", None) not in after       # the rest was fixed


def test_skipping_the_only_finding_of_a_rule_skips_that_fix():
    path = ".github/workflows/ci.yml"
    state = wf.fix_repository({path: TWO_JOBS}, resolver=resolver(), skip={(path, 1, "GHA-002")})
    assert "permissions:" not in state.files[0].fixed and "GHA-002" not in {i.rule_id for i in state.issues}


def test_removed_finding_is_kept_even_when_its_line_is_ambiguous():
    # Two identical checkouts in one job: the audit reports both on the first one's line.
    text = ("on: push\npermissions: {}\njobs:\n  b:\n    runs-on: ubuntu-latest\n    timeout-minutes: 5\n    steps:\n"
            "      - uses: ./a\n      - uses: actions/checkout@" + "a" * 40 + "\n      - run: echo\n"
            "      - uses: actions/checkout@" + "a" * 40 + "\n")
    path = ".github/workflows/ci.yml"
    issues = [i for i in wa.audit_workflow(text) if i.rule_id == "GHA-005"]
    state = wf.fix_repository({path: text}, resolver=resolver(), skip={(path, issues[1].line, "GHA-005")})
    wf_file = next((f for f in state.files if f.path == path), None)
    assert wf_file is None or wf_file.fixed is None or "persist-credentials" not in wf_file.fixed  # never fixed
