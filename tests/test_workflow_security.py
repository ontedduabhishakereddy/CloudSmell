"""Security guardrails for our GitHub Actions workflows (client request, Dec 2026).

Every workflow in this repo, and the CI template users copy, must pass
cloudsmell_polyglot.workflow_audit. A new or edited workflow that uses an
unpinned action, a broad token, pull_request_target, ${{ }} inside run:, a
checkout that keeps the token, or a job without a timeout fails here.
"""

from pathlib import Path

import pytest
import yaml

from cloudsmell_polyglot.workflow_audit import audit_workflow

PROJECT = Path(__file__).resolve().parents[1]
REPO = PROJECT.parent
WORKFLOWS = sorted((REPO / ".github" / "workflows").glob("*.yml")) + sorted((PROJECT / "ci" / "github").glob("*.yml"))


def test_there_are_workflows_to_check():
    assert any(p.parent.name == "workflows" for p in WORKFLOWS)
    assert any(p.name == "cloudsmell.yml" for p in WORKFLOWS)


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_workflow_follows_security_guardrails(path: Path):
    issues = audit_workflow(path.read_text(encoding="utf-8"))
    assert issues == [], "\n".join(f"{i.rule_id} [{i.job}] {i.message}" for i in issues)


def test_dependabot_updates_pinned_actions():
    cfg = yaml.safe_load((REPO / ".github" / "dependabot.yml").read_text(encoding="utf-8"))
    assert any(u["package-ecosystem"] == "github-actions" for u in cfg["updates"])


def test_ci_template_keeps_write_token_away_from_pull_request_code():
    doc = yaml.safe_load((PROJECT / "ci" / "github" / "cloudsmell.yml").read_text(encoding="utf-8"))
    assert doc["permissions"] == {}
    scan, comment = doc["jobs"]["scan"], doc["jobs"]["comment"]
    assert scan["permissions"] == {"contents": "read"}
    assert comment["permissions"] == {"pull-requests": "write"}
    # The job with the write token never checks out or runs pull request code.
    assert not any("checkout" in str(s.get("uses", "")) or "run" in s for s in comment["steps"])
    assert "@" in doc["env"]["CLOUDSMELL_INSTALL"].rsplit("/", 1)[-1]  # pinned install, not a branch


BAD = """
on: pull_request_target
jobs:
  build:
    runs-on: ubuntu-latest
    permissions: write-all
    steps:
      - uses: actions/checkout@v4
      - run: echo "${{ github.event.pull_request.title }}"
"""


def test_audit_catches_each_rule():
    rules = {i.rule_id for i in audit_workflow(BAD)}
    assert rules == {"GHA-001", "GHA-002", "GHA-003", "GHA-004", "GHA-005", "GHA-006"}


def test_audit_accepts_a_compliant_workflow():
    good = """
on: [pull_request]
permissions:
  contents: read
jobs:
  build:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@11d5960a326750d5838078e36cf38b85af677262 # v4.4.0
        with:
          persist-credentials: false
      - uses: ./local-action
      - run: echo "$TITLE"
        env:
          TITLE: ${{ github.event.pull_request.title }}
"""
    assert audit_workflow(good) == []


# ---------- rules GHA-007 .. GHA-018 ----------

from cloudsmell_polyglot.workflow_audit import RULES, audit_repository, is_guardrail_file  # noqa: E402

SHA = "11d5960a326750d5838078e36cf38b85af677262"
HEADER = "on: [push]\npermissions:\n  contents: read\njobs:\n  build:\n    runs-on: ubuntu-latest\n    timeout-minutes: 5\n"


def _rules(text):
    return {i.rule_id for i in audit_workflow(text)}


def _job(steps="", extra="", on="[push]"):
    return HEADER.replace("on: [push]", f"on: {on}").replace("    timeout-minutes: 5\n", f"    timeout-minutes: 5\n{extra}") + (
        f"    steps:\n{steps}" if steps else "    steps:\n      - run: echo ok\n")


@pytest.mark.parametrize("rule,bad,good", [
    ("GHA-007", "      - run: echo ok\n        env:\n          T: ghp_" + "a" * 36 + "\n",
                "      - run: echo ok\n        env:\n          T: ${{ secrets.T }}\n"),
    ("GHA-007", "      - run: aws s3 ls\n        env:\n          AWS_ACCESS_KEY_ID: AKIAIOSFODNN7EXAMPLE\n",
                "      - run: aws s3 ls\n        env:\n          AWS_ACCESS_KEY_ID: ${{ secrets.AWS_KEY }}\n"),
    ("GHA-008", "      - run: curl -sSL https://example.com/install.sh | bash\n",
                "      - run: curl -sSLo install.sh https://example.com/v1.2/install.sh && sha256sum -c sums && bash install.sh\n"),
    ("GHA-008", "      - run: wget -qO- https://get.example.com | sudo sh\n", "      - run: wget -q https://get.example.com/x.tar.gz\n"),
    ("GHA-009", f"      - uses: docker://alpine:3.20\n", f"      - uses: docker://alpine@sha256:{'b' * 64}\n"),
    ("GHA-012", "      - run: echo ok\n        env:\n          ACTIONS_ALLOW_UNSECURE_COMMANDS: true\n",
                "      - run: echo ok\n        env:\n          OTHER: true\n"),
    ("GHA-015", f"      - uses: actions/upload-artifact@v3\n", f"      - uses: actions/upload-artifact@v4\n"),
])
def test_step_rules(rule, bad, good):
    assert rule in _rules(_job(bad)), rule
    assert rule not in _rules(_job(good)), rule


def test_container_and_service_images_need_digests():
    bad = _job(extra="    container: node:20\n    services:\n      db:\n        image: postgres:16\n")
    issues = [i for i in audit_workflow(bad) if i.rule_id == "GHA-009"]
    assert len(issues) == 2
    good = _job(extra=f"    container:\n      image: node@sha256:{'c' * 64}\n")
    assert "GHA-009" not in _rules(good)


def test_self_hosted_runner_only_flagged_when_pull_requests_trigger_it():
    bad = _job(on="[pull_request]").replace("runs-on: ubuntu-latest", "runs-on: [self-hosted, linux]")
    assert "GHA-010" in _rules(bad)
    assert "GHA-010" not in _rules(bad.replace("on: [pull_request]", "on: [push]"))


def test_privileged_triggers():
    assert "GHA-011" in _rules(_job(on="issue_comment"))
    assert "GHA-011" in _rules(_job(on="\n  workflow_run:\n    workflows: [ci]\n    types: [completed]"))
    assert "GHA-011" not in _rules(_job(on="[pull_request]"))


def test_pwn_request_checkout_of_pull_request_head():
    steps = (f"      - uses: actions/checkout@{SHA}\n        with:\n          persist-credentials: false\n"
             "          ref: ${{ github.event.pull_request.head.sha }}\n")
    assert "GHA-014" in _rules(_job(steps, on="pull_request_target"))
    assert "GHA-014" not in _rules(_job(steps, on="[pull_request]"))  # unprivileged: fine
    assert "GHA-014" in _rules(_job("      - run: gh pr checkout 1\n", on="pull_request_target"))


def test_reusable_workflow_secrets_inherit():
    text = (HEADER.split("jobs:")[0] + f"jobs:\n  call:\n    uses: org/repo/.github/workflows/w.yml@{SHA}\n    secrets: inherit\n")
    assert _rules(text) == {"GHA-013"}


def test_oidc_token_at_top_level():
    text = _job().replace("  contents: read\n", "  contents: read\n  id-token: write\n")
    assert "GHA-016" in _rules(text)


def test_line_numbers_point_at_the_problem():
    text = _job(f"      - uses: actions/checkout@{SHA}\n        with:\n          persist-credentials: false\n"
                "      - run: curl https://x.sh | bash\n")
    issue = next(i for i in audit_workflow(text) if i.rule_id == "GHA-008")
    assert text.splitlines()[issue.line - 1].strip().startswith("- run: curl")


def test_every_rule_is_documented_with_verified_links():
    doc = (PROJECT / "docs" / "guardrails.md").read_text(encoding="utf-8")
    for rule in RULES.values():
        assert f"### {rule.id}" in doc, rule.id
        assert rule.docs and all(u.startswith("https://") for u in rule.docs)
        for url in rule.docs:
            assert url in doc, (rule.id, url)


def test_repository_rules():
    wf = {".github/workflows/ci.yml": _job()}
    assert {i["rule_id"] for i in audit_repository(wf).repository} == {"GHA-017", "GHA-018"}
    ok = {**wf, ".github/dependabot.yml": "version: 2\nupdates:\n  - package-ecosystem: github-actions\n    directory: /\n",
          ".github/CODEOWNERS": "/.github/workflows/ @org/security\n"}
    result = audit_repository(ok)
    assert result.repository == [] and result.summary["issues"] == 0 and result.summary["compliant_workflows"] == 1
    nuget_only = {**ok, ".github/dependabot.yml": "version: 2\nupdates:\n  - package-ecosystem: nuget\n    directory: /\n"}
    assert [i["rule_id"] for i in audit_repository(nuget_only).repository] == ["GHA-017"]
    no_wf = audit_repository({"README.md": "x"})
    assert no_wf.summary["workflows"] == 0 and no_wf.repository == []


def test_guardrail_file_filter():
    assert is_guardrail_file(".github/workflows/ci.yml") and is_guardrail_file(".github/workflows/x.yaml")
    assert is_guardrail_file(".github/CODEOWNERS") and is_guardrail_file("renovate.json")
    assert not is_guardrail_file("src/app.py") and not is_guardrail_file(".github/workflows/sub/x.yml")


def test_github_fetch_with_guardrail_filter():
    import io
    import tarfile

    from cloudsmell_polyglot import github

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in {"o-r-abc1234/.github/workflows/ci.yml": b"on: push\n", "o-r-abc1234/src/app.py": b"x=1\n"}.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    buf.seek(0)
    fetched = github.read_archive(buf, github.RepoRef("o", "r"), keep=is_guardrail_file)
    assert [p for p, _ in fetched.files] == [".github/workflows/ci.yml"]


def test_injection_is_an_error_only_for_untrusted_input():
    wf = """
on: pull_request
permissions: {}
jobs:
  build:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - name: Title
        run: echo "${{ github.event.pull_request.title }}"
      - name: Branch
        run: echo "${{ github.head_ref }}"
      - name: Matrix
        run: echo "${{ matrix.arch }}"
"""
    found = [i.to_dict() for i in audit_workflow(wf) if i.rule_id == "GHA-004"]
    assert [(i["severity"], "untrusted" in i["message"]) for i in found] == [
        ("error", True), ("error", True), ("warning", False)]
    assert "github.event.pull_request.title" in found[0]["message"]


def test_line_numbers_skip_comments():
    wf = """# Uses `pull_request_target` because of reasons
on:
  pull_request_target:
permissions: {}
jobs: {}
"""
    found = {i.rule_id: i.line for i in audit_workflow(wf)}
    assert found["GHA-003"] == 3


def test_slsa_generator_may_use_a_release_tag():
    wf = """
on: push
permissions: {}
jobs:
  provenance:
    uses: slsa-framework/slsa-github-generator/.github/workflows/generator_generic_slsa3.yml@v2.1.0
"""
    assert "GHA-001" not in {i.rule_id for i in audit_workflow(wf)}
