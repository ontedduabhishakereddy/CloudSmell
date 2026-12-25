"""Phase 3 (client spec): commit the fixed files, push a branch and raise a pull request.

Works on GitHub through its REST API; nothing is cloned or written locally:

1. prepare(): check the token, push access to the head repository (the user's
   fork, or their own repository), the target branch and the scanned commit,
   and suggest a branch name, commit message and pull request text.
2. publish(): create one commit with the fixed files on top of the scanned
   commit (Git Data API: tree + commit), then create the branch pointing at it
   ("push"), then open the pull request. The branch is created only after the
   commit exists, so a failure part-way leaves nothing visible in the
   repository. If the pull request cannot be created automatically, the result
   explains how to open it by hand, with a link that preselects both branches.

The token is used for the API calls only; it is never stored or returned.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Callable

from cloudsmell_polyglot.workflow_fix import AUTO_FIX

from cloudsmell_polyglot.github import API, WEB, _ssl_context, parse_url

PUSHED_MESSAGE = "Your changes have been successfully committed and pushed!"
PR_CREATED_MESSAGE = "Your Pull Request has been successfully created. Click here to view it."
PR_MANUAL_MESSAGE = "Your changes are pushed and ready. Follow the provided steps to raise your Pull Request."

_BRANCH = re.compile(r"^(?!/)(?!.*//)(?!.*\.\.)(?!.*\.lock$)(?!.*/$)[A-Za-z0-9._/-]{1,200}$")
MAX_URL_BODY = 1500  # longer PR descriptions are copied by hand instead of passed in the link


class GitHubAPIError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class GitHubAPI:
    """Minimal authenticated GitHub REST client (standard library only)."""

    def __init__(self, token: str):
        self.token = token

    def request(self, method: str, path: str, body: dict | None = None) -> tuple[dict | list, dict]:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(API + path, data=data, method=method, headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self.token}",
            "User-Agent": "cloudsmell",
            "X-GitHub-Api-Version": "2022-11-28",
            **({"Content-Type": "application/json"} if data else {}),
        })
        try:
            with urllib.request.urlopen(req, timeout=30, context=_ssl_context()) as resp:
                raw = resp.read()
                return (json.loads(raw) if raw else {}), dict(resp.headers)
        except urllib.error.HTTPError as e:
            raise GitHubAPIError(e.code, _error_text(e)) from None
        except urllib.error.URLError as e:
            raise GitHubAPIError(0, f"cannot reach GitHub: {e.reason}") from None


def _error_text(e: urllib.error.HTTPError) -> str:
    try:
        body = json.loads(e.read().decode(errors="replace"))
    except (ValueError, OSError):
        return f"HTTP {e.code}"
    details = "; ".join(str(x.get("message") or x.get("code") or x) for x in body.get("errors") or [] if isinstance(x, dict))
    return f"HTTP {e.code}: {body.get('message', '')}" + (f" ({details})" if details else "")


# -- text generation ----------------------------------------------------------------

def suggested_branch(now: datetime | None = None, kind: str = "smells") -> str:
    now = now or datetime.now(timezone.utc)
    what = "workflow-security" if kind == "guardrails" else "cloud-smells"
    return f"cloudcostguard/fix-{what}-{now:%Y%m%d-%H%M}"


def commit_message(fixed_issues: list[dict], changed_files: list[str]) -> str:
    rules = Counter(i["rule_id"] for i in fixed_issues)
    head = f"Fix {len(fixed_issues)} cloud cost smell{'s' if len(fixed_issues) != 1 else ''} ({', '.join(sorted(rules))})"
    lines = [head, ""]
    for path in changed_files:
        for i in (x for x in fixed_issues if x["file"] == path):
            lines.append(f"- {path}: {i['rule_id']} {i['message']}")
    if "cloudcostguard-waivers.yml" in changed_files:
        lines.append("- cloudcostguard-waivers.yml: documented exceptions (waivers) reviewed on the website")
    lines += ["", "Found and fixed with CloudCostGuard; each fix was re-scanned before it was kept."]
    return "\n".join(lines)


def pr_title(fixed_issues: list[dict]) -> str:
    n = len(fixed_issues)
    return f"Fix {n} cloud cost smell{'s' if n != 1 else ''} (N+1 calls, client per call, missing pagination)"


def pr_body(fixed_issues: list[dict], not_fixed: list[dict], changed_files: list[str]) -> str:
    names = {"CS-001": "N+1 cloud calls", "CS-003": "Missing pagination", "CS-004": "Client per call"}
    out = ["## What this changes", "",
           "This pull request fixes wasteful cloud SDK usage (\"cloud smells\") that increase API calls, cost and latency.", "",
           "| File | Rule | Issue |", "|------|------|-------|"]
    out += [f"| `{i['file']}` | {i['rule_id']} {names.get(i['rule_id'], '')} | {i['message']} |"
            for i in fixed_issues]
    out += ["", f"{len(changed_files)} file(s) changed."]
    if "cloudcostguard-waivers.yml" in changed_files:
        out += ["", "`cloudcostguard-waivers.yml` records findings the reviewer accepted as exceptions, each with a reason; "
                "the scanner, pre-commit hook and CI skip them."]
    if not_fixed:
        out += ["", "## Not fixed", "", "These issues could not be fixed automatically and still need attention:", ""]
        out += [f"- `{i['file']}` line {i['line']}: {i['rule_id']} {i['message']} ({i.get('reason') or 'no fix'})" for i in not_fixed]
    out += ["", "## How the fixes were checked", "",
            "Each fixed file still parses, the smell is gone when the file is scanned again, and no new smell was added. "
            "The fixes were not run against tests, so please review the changes before merging.", "",
            "_Generated by CloudCostGuard._"]
    return "\n".join(out)


def guard_commit_message(fixed_issues: list[dict], changed_files: list[str]) -> str:
    rules = Counter(i["rule_id"] for i in fixed_issues)
    n = len(fixed_issues)
    lines = [f"Harden GitHub Actions workflows: fix {n} guardrail finding{'s' if n != 1 else ''} ({', '.join(sorted(rules))})", ""]
    for path in changed_files:
        for i in (x for x in fixed_issues if x["file"] == path):
            lines.append(f"- {path}: {i['rule_id']} {i['message']}")
    lines += ["", "Found and fixed with CloudCostGuard; every change was re-checked against all guardrail rules."]
    return "\n".join(lines)


def guard_pr_title(fixed_issues: list[dict]) -> str:
    n = len(fixed_issues)
    return f"Harden GitHub Actions workflows ({n} security finding{'s' if n != 1 else ''} fixed)"


def guard_pr_body(fixed_issues: list[dict], not_fixed: list[dict], changed_files: list[str], recheck: dict | None) -> str:
    rules = Counter(i["rule_id"] for i in fixed_issues)
    out = ["## What this changes", "",
           "This pull request hardens the repository's GitHub Actions workflows against supply-chain and token attacks, "
           "following GitHub's security hardening guide.", ""]
    out += [f"- **{r}** ({n}): {AUTO_FIX.get(r, '')}" for r, n in sorted(rules.items())]
    out += ["", "| File | Rule | Finding |", "|------|------|---------|"]
    out += [f"| `{i['file']}` | {i['rule_id']} | {i['message']} |" for i in fixed_issues]
    notes = [i for i in fixed_issues if i.get("reason")]
    if notes:
        out += ["", "## Please check", ""]
        out += [f"- `{i['file']}`: {i['rule_id']} {i['reason']}" for i in notes]
    if not_fixed:
        out += ["", "## Not fixed (need a decision)", ""]
        out += [f"- `{i['file']}`: {i['rule_id']} {i['message']} ({i.get('reason') or 'manual change'})" for i in not_fixed]
    out += ["", "## How the changes were checked", ""]
    if recheck:
        b, a = recheck["before"], recheck["after"]
        out.append(f"The repository was audited again with these changes: {b['issues']} finding(s) before, {a['issues']} after "
                   f"({b['errors']} → {a['errors']} errors).")
    out += ["Every edited file is valid YAML and no new finding was introduced. The workflows were not run, "
            "so please let CI run on this pull request before merging.", "", "_Generated by CloudCostGuard._"]
    return "\n".join(out)


# -- prepare --------------------------------------------------------------------------

@dataclass
class Plan:
    ready: bool
    user: str | None = None
    token_scopes: str | None = None             # classic tokens only
    mode: str | None = None                     # "fork" (PR to the parent) | "same-repo"
    head_repo: str | None = None                # where the branch is pushed
    head_url: str | None = None
    base_repo: str | None = None                # where the pull request is opened
    base_branch: str | None = None
    commit: str | None = None                   # full SHA the fix is based on
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    suggested: dict = field(default_factory=dict)
    files: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def prepare(api: GitHubAPI, fix_result: dict, fork_url: str | None = None) -> Plan:
    """Check everything needed to push and open a pull request; nothing is written."""
    plan = Plan(ready=False)
    scanned = fix_result.get("repository") or {}
    changed = [f for f in fix_result.get("files", []) if f.get("fixed") is not None]
    # Waivers edited on the website (and a minimal config) are committed with the fixes.
    plan.files = [f["path"] for f in changed] + sorted(fix_result.get("extra_files") or {})
    if not scanned.get("owner"):
        plan.errors.append("These fixes did not come from a GitHub repository scan, so there is nothing to push to. "
                           "Scan the repository by its GitHub URL, fix it, then try again.")
        return plan
    if not plan.files:
        plan.errors.append("No files were changed by the fix step, so there is nothing to commit.")
        return plan

    try:
        user, headers = api.request("GET", "/user")
    except GitHubAPIError as e:
        plan.errors.append("The GitHub token was not accepted" + (" (it may be wrong or expired)" if e.status == 401 else "") + f": {e}")
        return plan
    plan.user = user.get("login")
    # Classic tokens report their scopes in this header ("" = no scopes); fine-grained tokens send no header.
    scopes = next((v for k, v in headers.items() if k.lower() == "x-oauth-scopes"), None)
    plan.token_scopes = scopes
    if scopes is not None and not {"repo", "public_repo"} & {s.strip() for s in scopes.split(",")}:
        plan.errors.append(f"This classic token (account {plan.user}) cannot write code: its scopes are "
                           f"'{scopes or 'none'}'. Create a new classic token with the 'repo' scope ticked.")
        return plan

    scanned_full = f"{scanned['owner']}/{scanned['repo']}"
    head_ref = parse_url(fork_url) if fork_url else None
    if fork_url and head_ref is None:
        plan.errors.append("The fork URL is not a GitHub repository URL (expected https://github.com/your-name/repo).")
        return plan
    head_full = f"{head_ref.owner}/{head_ref.repo}" if head_ref else scanned_full

    try:
        head, _ = api.request("GET", f"/repos/{head_full}")
    except GitHubAPIError as e:
        plan.errors.append(f"Cannot open {head_full} with this token: {e}")
        return plan
    plan.head_repo, plan.head_url = head["full_name"], head.get("html_url") or f"{WEB}/{head['full_name']}"
    if not (head.get("permissions") or {}).get("push"):
        hint = (" Fork it on GitHub and enter your fork's URL." if not fork_url else
                " Make sure the token belongs to the fork's owner and has the 'repo' scope (classic) or Contents: write (fine-grained).")
        plan.errors.append(f"This token cannot push to {plan.head_repo}.{hint}")
        return plan

    parent = head.get("parent") or {}
    if head.get("fork") and parent.get("full_name"):
        plan.mode, plan.base_repo = "fork", parent["full_name"]
        plan.base_branch = parent.get("default_branch") or "main"
        if scanned_full not in (plan.head_repo, plan.base_repo):
            plan.errors.append(f"{plan.head_repo} is a fork of {plan.base_repo}, but the code you fixed came from {scanned_full}.")
            return plan
    else:
        plan.mode, plan.base_repo = "same-repo", plan.head_repo
        plan.base_branch = head.get("default_branch") or "main"
        if scanned_full != plan.head_repo:
            plan.errors.append(f"{plan.head_repo} is not a fork of {scanned_full}. Enter the URL of your fork of {scanned_full}.")
            return plan
        if fork_url is None and not scanned.get("fork"):
            plan.warnings.append(f"{plan.head_repo} is not a fork: the pull request will be opened inside this repository, "
                                 f"from a new branch into {plan.base_branch}.")

    short = scanned.get("commit")
    try:
        commit, _ = api.request("GET", f"/repos/{plan.head_repo}/commits/{short}")
        plan.commit = commit["sha"]
    except GitHubAPIError:
        plan.errors.append(f"The scanned commit {short} is not in {plan.head_repo}. Sync your fork with {scanned_full} "
                           f"(Sync fork on GitHub), or scan your fork's URL, then fix and try again.")
        return plan

    try:
        cmp, _ = api.request("GET", f"/repos/{plan.base_repo}/compare/{plan.commit}...{urllib.parse.quote(plan.base_branch, safe='')}")
        if cmp.get("ahead_by"):
            plan.warnings.append(f"{plan.base_repo}:{plan.base_branch} has {cmp['ahead_by']} new commit(s) since the scanned code. "
                                 "The pull request is based on the scanned commit; GitHub will show conflicts if the same lines changed.")
    except GitHubAPIError:
        pass  # e.g. the commit only exists in the fork; not an error

    fixed = [i for i in fix_result.get("issues", []) if i["status"] == "fixed"]
    not_fixed = [i for i in fix_result.get("issues", []) if i["status"] != "fixed"]
    if fix_result.get("kind") == "both":
        title = "Fix cloud smells and GitHub Actions workflows"
        lines = [f"- `{i['file']}` · {i['rule_id']} · {i['message']}" for i in fixed]
        plan.suggested = {"branch": suggested_branch(), "pr_title": title, "commit_message": title,
                          "pr_body": "\n".join([title, "", *lines, "", "Changed files", *plan.files])}
    elif fix_result.get("kind") == "guardrails":
        plan.suggested = {
            "branch": suggested_branch(kind="guardrails"),
            "commit_message": guard_commit_message(fixed, plan.files),
            "pr_title": guard_pr_title(fixed),
            "pr_body": guard_pr_body(fixed, not_fixed, plan.files, fix_result.get("recheck")),
        }
    else:
        plan.suggested = {
            "branch": suggested_branch(),
            "commit_message": commit_message(fixed, plan.files),
            "pr_title": pr_title(fixed),
            "pr_body": pr_body(fixed, not_fixed, plan.files),
        }
    plan.ready = True
    return plan


# -- publish --------------------------------------------------------------------------

STEPS = [
    ("access", "Check access and branch name"),
    ("commit", "Commit the fixed files"),
    ("push", "Push the branch"),
    ("pr", "Create the pull request"),
]


@dataclass
class PublishRequest:
    head_repo: str
    base_repo: str
    base_branch: str
    commit: str               # full SHA the fix is based on
    branch: str
    commit_message: str
    pr_title: str
    pr_body: str
    create_pr: bool = True


@dataclass
class PublishState:
    steps: list[dict] = field(default_factory=lambda: [{"id": s, "label": l, "status": "pending", "detail": None} for s, l in STEPS])
    done: bool = False
    pushed: bool = False
    message: str | None = None
    pr_message: str | None = None
    branch_url: str | None = None
    commit_url: str | None = None
    pr_url: str | None = None
    manual: dict | None = None
    error: str | None = None

    def step(self, step_id: str, status: str, detail: str | None = None) -> None:
        for s in self.steps:
            if s["id"] == step_id:
                s["status"], s["detail"] = status, detail

    def to_dict(self) -> dict:
        return asdict(self)


def manual_steps(req: PublishRequest) -> dict:
    """Everything needed to open the pull request by hand."""
    head_owner, head_name = req.head_repo.split("/", 1)
    q = urllib.parse.quote
    if req.head_repo == req.base_repo:
        compare = f"{WEB}/{req.base_repo}/compare/{q(req.base_branch, safe='')}...{q(req.branch, safe='')}"
        head_label = req.branch
    else:
        compare = f"{WEB}/{req.base_repo}/compare/{q(req.base_branch, safe='')}...{head_owner}:{head_name}:{q(req.branch, safe='')}"
        head_label = f"{head_owner}:{req.branch}"
    params = {"expand": "1", "title": req.pr_title}
    if len(req.pr_body) <= MAX_URL_BODY:
        params["body"] = req.pr_body
    return {
        "compare_url": compare + "?" + urllib.parse.urlencode(params),
        "repository_url": f"{WEB}/{req.base_repo}",
        "head": head_label,
        "base": f"{req.base_repo}:{req.base_branch}",
        "title": req.pr_title,
        "body": req.pr_body,
        "steps": [
            "Open the link below; GitHub shows the 'Open a pull request' page with both branches selected.",
            f"Check that 'base' is {req.base_branch} in {req.base_repo} and 'compare' is {head_label}.",
            "Paste the title and description below if they are not filled in.",
            "Click 'Create pull request'.",
        ],
    }


def publish(api: GitHubAPI, req: PublishRequest, files: dict[str, str],
            on_update: Callable[[PublishState, str | None], None] | None = None) -> PublishState:
    """Commit `files` ({path: new content}) on req.branch and open the pull request."""
    state = PublishState()

    def update(msg: str | None = None) -> None:
        if on_update:
            on_update(state, msg)

    def fail(step_id: str, message: str) -> PublishState:
        state.step(step_id, "failed", message)
        state.error, state.done = message, True
        update(f"Stopped: {message}")
        return state

    # 1. access + branch
    state.step("access", "running")
    update("Checking access")
    if not _BRANCH.match(req.branch):
        return fail("access", f"'{req.branch}' is not a valid branch name")
    if req.head_repo == req.base_repo and req.branch == req.base_branch:
        return fail("access", "the new branch must be different from the target branch")
    try:
        repo, _ = api.request("GET", f"/repos/{req.head_repo}")
        if not (repo.get("permissions") or {}).get("push"):
            return fail("access", f"this token cannot push to {req.head_repo}")
        api.request("GET", f"/repos/{req.base_repo}/branches/{urllib.parse.quote(req.base_branch, safe='')}")
    except GitHubAPIError as e:
        return fail("access", f"cannot check {req.head_repo} / target branch {req.base_branch}: {e}")
    try:
        api.request("GET", f"/repos/{req.head_repo}/git/ref/heads/{urllib.parse.quote(req.branch, safe='/')}")
        return fail("access", f"branch '{req.branch}' already exists in {req.head_repo}; choose another name")
    except GitHubAPIError as e:
        if e.status != 404:
            return fail("access", f"cannot check branch '{req.branch}': {e}")
    state.step("access", "done", f"{req.head_repo} · new branch {req.branch}")
    update("Access OK")

    # 2. commit: tree with the changed files on top of the scanned commit, keeping file modes
    state.step("commit", "running")
    update(f"Committing {len(files)} file(s)")
    try:
        base, _ = api.request("GET", f"/repos/{req.head_repo}/git/commits/{req.commit}")
        modes = {}
        try:
            tree, _ = api.request("GET", f"/repos/{req.head_repo}/git/trees/{base['tree']['sha']}?recursive=1")
            modes = {e["path"]: e["mode"] for e in tree.get("tree", []) if e.get("type") == "blob"}
        except GitHubAPIError:
            pass
        entries = [{"path": p, "mode": modes.get(p, "100644"), "type": "blob", "content": c} for p, c in sorted(files.items())]
        new_tree, _ = api.request("POST", f"/repos/{req.head_repo}/git/trees", {"base_tree": base["tree"]["sha"], "tree": entries})
        commit, _ = api.request("POST", f"/repos/{req.head_repo}/git/commits",
                                {"message": req.commit_message, "tree": new_tree["sha"], "parents": [req.commit]})
    except GitHubAPIError as e:
        hint = (f" GitHub answers 404 when the token may read but not write: make sure the token belongs to "
                f"{req.head_repo.split('/')[0]} and has the 'repo' scope (classic) or Contents: Read and write "
                f"for {req.head_repo} (fine-grained).") if e.status == 404 else ""
        return fail("commit", f"could not create the commit: {e}.{hint}")
    state.commit_url = f"{WEB}/{req.head_repo}/commit/{commit['sha']}"
    state.step("commit", "done", f"commit {commit['sha'][:7]} · {len(files)} file(s)")
    update("Commit created")

    # 3. push = create the branch at the new commit
    state.step("push", "running")
    update(f"Pushing branch {req.branch}")
    try:
        api.request("POST", f"/repos/{req.head_repo}/git/refs", {"ref": f"refs/heads/{req.branch}", "sha": commit["sha"]})
    except GitHubAPIError as e:
        return fail("push", f"could not push branch '{req.branch}': {e}")
    state.pushed = True
    state.message = PUSHED_MESSAGE
    state.branch_url = f"{WEB}/{req.head_repo}/tree/{urllib.parse.quote(req.branch, safe='/')}"
    state.step("push", "done", f"{req.head_repo}:{req.branch}")
    update("Branch pushed")

    # 4. pull request (automatic, or manual steps)
    manual = manual_steps(req)
    if not req.create_pr:
        state.step("pr", "skipped", "automatic creation turned off")
        state.manual, state.pr_message = manual, PR_MANUAL_MESSAGE
    else:
        state.step("pr", "running")
        update("Creating the pull request")
        head = req.branch if req.head_repo == req.base_repo else f"{req.head_repo.split('/')[0]}:{req.branch}"
        body = {"title": req.pr_title, "body": req.pr_body, "head": head, "base": req.base_branch}
        if req.head_repo != req.base_repo:
            body["head_repo"] = req.head_repo
            body["maintainer_can_modify"] = True
        try:
            pr, _ = api.request("POST", f"/repos/{req.base_repo}/pulls", body)
            state.pr_url = pr.get("html_url")
            state.pr_message = PR_CREATED_MESSAGE
            state.step("pr", "done", f"#{pr.get('number')}")
        except GitHubAPIError as e:
            state.manual, state.pr_message = {**manual, "reason": str(e)}, PR_MANUAL_MESSAGE
            state.step("pr", "manual", f"could not be created automatically: {e}")
    state.done = True
    update("Done")
    return state
