"""Security guardrails for GitHub Actions workflows.

Checks workflow files (and, for a whole repository, a few repository settings
files) against the rules in RULES. Each rule cites the official GitHub
documentation it is based on; docs/guardrails.md explains every rule with a bad
and a good example.

Used by:
- tests/test_workflow_security.py: our own workflows and the CI template must
  pass every workflow rule, so a regression fails the test suite;
- the Guardrails page of the web UI and `cloudsmell guardrails` (CLI), which can
  also audit any GitHub repository by URL.

Workflow rules (checked per file): GHA-001 .. GHA-016.
Repository rules (need the repository's files): GHA-017, GHA-018.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import PurePosixPath

import yaml

# Verified references (checked 2026-12-06).
_DOC = {
    "secure_use": "https://docs.github.com/en/actions/reference/security/secure-use",
    "script_injection": "https://docs.github.com/en/actions/concepts/security/script-injections",
    "token_permissions": "https://docs.github.com/en/actions/writing-workflows/choosing-what-your-workflow-does/controlling-permissions-for-github_token",
    "workflow_syntax": "https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax",
    "events": "https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows",
    "oidc": "https://docs.github.com/en/actions/concepts/security/openid-connect",
    "dependabot": "https://docs.github.com/en/code-security/dependabot/working-with-dependabot/keeping-your-actions-up-to-date-with-dependabot",
    "codeowners": "https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-code-owners",
    "reuse": "https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows",
    "pwn_requests": "https://securitylab.github.com/resources/github-actions-preventing-pwn-requests/",
    "untrusted_input": "https://securitylab.github.com/resources/github-actions-untrusted-input/",
    "set_env": "https://blog.github.com/changelog/2020-10-01-github-actions-deprecating-set-env-and-add-path-commands/",
    "checkout": "https://github.com/actions/checkout",
    "scorecard": "https://github.com/ossf/scorecard/blob/main/docs/checks.md",
    "node16": "https://blog.github.com/changelog/2023-09-22-github-actions-transitioning-from-node-16-to-node-20/",
    "artifact_v3": "https://blog.github.com/changelog/2024-04-16-deprecation-notice-v3-of-the-artifact-actions/",
}


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    severity: str          # "error" or "warning"
    scope: str             # "workflow" or "repository"
    why: str
    fix: str
    docs: tuple[str, ...]

    def to_dict(self) -> dict:
        return {**asdict(self), "docs": list(self.docs)}


_RULE_LIST = [
    Rule("GHA-001", "Action not pinned to a full commit SHA", "error", "workflow",
         "A tag such as @v4 or a branch can be moved to different code at any time, so a compromised "
         "action would run in your workflow with your token and secrets.",
         "Pin every third-party action and reusable workflow to a full 40-character commit SHA, with the "
         "version in a comment (uses: owner/action@<sha> # v4.2.0). Let Dependabot update the SHAs. "
         "Exception: SLSA's generator workflows must be referenced by release tag, and are not reported.",
         (_DOC["secure_use"], _DOC["scorecard"])),
    Rule("GHA-002", "Missing or overly broad token permissions", "error", "workflow",
         "Without a permissions key the GITHUB_TOKEN gets the repository's default, which can include write "
         "access to code, packages and releases. write-all gives every scope.",
         "Set top-level `permissions: {}` or `contents: read`, and grant extra scopes only to the job that "
         "needs them.",
         (_DOC["token_permissions"], _DOC["scorecard"])),
    Rule("GHA-003", "pull_request_target trigger", "error", "workflow",
         "pull_request_target runs in the context of the base repository, with secrets and a write token, "
         "for pull requests opened from forks.",
         "Use the pull_request trigger. If you really need pull_request_target, never check out or run the "
         "pull request's code in it (see GHA-014).",
         (_DOC["events"], _DOC["pwn_requests"])),
    Rule("GHA-004", "Expression inside a run: script (injection risk)", "error", "workflow",
         "${{ }} expressions are pasted into the shell script before it runs, so a pull request title, branch "
         "name or comment can inject shell commands. Reported as an error when the expression is one of the "
         "values GitHub lists as attacker-controlled (titles, bodies, comments, commit messages, branch names); "
         "other expressions (matrix values, step outputs, inputs) are reported as a hardening warning.",
         "Pass the value through an environment variable (env: TITLE: ${{ github.event.pull_request.title }}) "
         "and use \"$TITLE\" in the script.",
         (_DOC["script_injection"], _DOC["secure_use"], _DOC["untrusted_input"])),
    Rule("GHA-005", "Checkout keeps the token on disk", "warning", "workflow",
         "actions/checkout stores the GITHUB_TOKEN for later git commands by default; any later step, "
         "including third-party actions and build scripts, can read it.",
         "Set `persist-credentials: false` on actions/checkout unless a later step must push.",
         (_DOC["checkout"],)),
    Rule("GHA-006", "Job has no timeout", "warning", "workflow",
         "A hung job runs until GitHub's default limit, using paid runner minutes and blocking the queue.",
         "Set `timeout-minutes` on every job.",
         (_DOC["workflow_syntax"],)),
    Rule("GHA-007", "Hard-coded secret or token", "error", "workflow",
         "Anything in a workflow file is readable by everyone who can read the repository, and stays in the "
         "git history even after it is deleted.",
         "Remove it, revoke the credential, and store it as an encrypted secret (${{ secrets.NAME }}).",
         (_DOC["secure_use"],)),
    Rule("GHA-008", "Remote script piped into a shell", "warning", "workflow",
         "curl ... | bash runs whatever the server returns at that moment, without a pinned version or a "
         "checksum.",
         "Download the script or binary at a fixed version, verify its checksum, then run it; or use a "
         "pinned action.",
         (_DOC["scorecard"], _DOC["secure_use"])),
    Rule("GHA-009", "Container image not pinned to a digest", "warning", "workflow",
         "An image tag such as node:20 or :latest can point to a different image tomorrow.",
         "Reference container, service and docker:// images by digest (image@sha256:...).",
         (_DOC["scorecard"], _DOC["workflow_syntax"])),
    Rule("GHA-010", "Self-hosted runner reachable from pull requests", "warning", "workflow",
         "Code from a pull request runs on your own machine, which may keep files, credentials or network "
         "access between jobs.",
         "Use GitHub-hosted runners for workflows that pull requests can trigger, or ephemeral, isolated "
         "self-hosted runners.",
         (_DOC["secure_use"],)),
    Rule("GHA-011", "Privileged trigger (workflow_run / issue_comment)", "warning", "workflow",
         "These triggers run with secrets and a write token on the default branch, but react to events that "
         "anyone can cause (a comment, a pull request's workflow finishing).",
         "Do not use data or artifacts from the triggering event without validating them, and check who "
         "triggered the run before doing anything privileged.",
         (_DOC["events"], _DOC["pwn_requests"])),
    Rule("GHA-012", "Insecure workflow commands re-enabled", "error", "workflow",
         "ACTIONS_ALLOW_UNSECURE_COMMANDS turns back on the set-env and add-path commands, which GitHub "
         "deprecated because any log output could change the environment of later steps.",
         "Remove the variable and write to $GITHUB_ENV / $GITHUB_PATH instead.",
         (_DOC["set_env"], _DOC["secure_use"])),
    Rule("GHA-013", "All secrets passed to a reusable workflow", "warning", "workflow",
         "`secrets: inherit` hands every repository and organization secret to the called workflow, not just "
         "the ones it needs.",
         "Pass only the secrets the called workflow uses: secrets: { NAME: ${{ secrets.NAME }} }.",
         (_DOC["reuse"],)),
    Rule("GHA-014", "Pull request code checked out in a privileged workflow", "error", "workflow",
         "Checking out the pull request's head in a pull_request_target or workflow_run workflow runs "
         "untrusted code with secrets and a write token (a \"pwn request\").",
         "Run untrusted code only under the pull_request trigger; pass results to a privileged workflow as "
         "data (artifacts), and treat them as untrusted.",
         (_DOC["pwn_requests"], _DOC["events"])),
    Rule("GHA-015", "Deprecated action version", "warning", "workflow",
         "Old major versions of the official actions run on retired Node.js runtimes or were shut down, and "
         "no longer receive security fixes.",
         "Upgrade to the current major version (and pin it to its commit SHA).",
         (_DOC["node16"], _DOC["artifact_v3"])),
    Rule("GHA-016", "OIDC token granted to the whole workflow", "warning", "workflow",
         "`id-token: write` at the top level lets every job request a cloud login token, not just the deploy "
         "job.",
         "Grant `id-token: write` only in the permissions of the job that logs in to the cloud.",
         (_DOC["workflow_syntax"], _DOC["oidc"])),
    Rule("GHA-017", "Actions are not kept up to date", "warning", "repository",
         "Pinned SHAs never change by themselves, so security fixes in actions are missed unless something "
         "updates them.",
         "Add .github/dependabot.yml with `package-ecosystem: github-actions` (or a Renovate config).",
         (_DOC["dependabot"],)),
    Rule("GHA-018", "Workflow changes are not reviewed by code owners", "warning", "repository",
         "Anyone with write access can change a workflow, and with it what runs with your secrets.",
         "Add a CODEOWNERS file (root, .github/ or docs/) with an entry covering /.github/workflows/, and "
         "require code owner review in branch protection.",
         (_DOC["codeowners"], _DOC["secure_use"])),
]

RULES: dict[str, Rule] = {r.id: r for r in _RULE_LIST}
PARSE_ERROR = "GHA-000"

_PINNED = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")
_UNTRUSTED_TRIGGERS = {"pull_request", "pull_request_target", "pull_request_review", "pull_request_review_comment",
                       "issue_comment", "issues", "discussion", "discussion_comment", "workflow_run", "fork"}
_PRIVILEGED_CHECKOUT = re.compile(
    r"github\.event\.pull_request\.head\.|github\.head_ref|github\.event\.workflow_run\.head_|refs/pull/", re.I)
_SECRET_PATTERNS = [
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"), "GitHub token"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,}\b"), "GitHub fine-grained token"),
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), "AWS access key ID"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "private key"),
    (re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}"), "Slack token"),
    (re.compile(r"https://hooks\.slack\.com/services/[A-Za-z0-9/]{20,}"), "Slack webhook URL"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"), "Google API key"),
    (re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{32,}"), "API secret key"),
    (re.compile(r"\bnpm_[A-Za-z0-9]{36}\b"), "npm token"),
]
_PIPE_TO_SHELL = re.compile(
    r"\b(?:curl|wget)\b[^\n|;]*\|\s*(?:sudo\s+(?:-\S+\s+)*)?(?:ba|z|da|k)?sh\b"
    r"|\b(?:ba|z)?sh\s+<\(\s*(?:curl|wget)\b"
    r"|\biex\b\s*\(?\s*\(?\s*(?:iwr|irm|invoke-webrequest|invoke-restmethod|new-object\s+net\.webclient)\b",
    re.I)
# Official actions whose older majors run on a retired Node.js runtime or were shut down: name -> first good major.
_MIN_MAJOR = {
    "actions/checkout": 4, "actions/setup-node": 4, "actions/setup-python": 5, "actions/setup-java": 4,
    "actions/setup-dotnet": 4, "actions/setup-go": 5, "actions/cache": 4, "actions/upload-artifact": 4,
    "actions/download-artifact": 4, "actions/github-script": 7,
}


# SLSA's generator must be referenced by its release tag so provenance can be verified
# (https://github.com/slsa-framework/slsa-github-generator#referencing-slsa-builders-and-generators);
# OpenSSF Scorecard exempts it from pinning for the same reason.
_TAG_REQUIRED = re.compile(r"slsa-framework/slsa-github-generator/\.github/workflows/[\w.-]+@v\d+\.\d+\.\d+$")

# Values GitHub's "secure use" guide lists as attacker-controlled when used in a run: script.
_UNTRUSTED_EXPR = re.compile(
    r"github\.head_ref"
    r"|github\.event\.(?:issue|pull_request|discussion)\.(?:title|body)"
    r"|github\.event\.(?:comment|review|review_comment)\.body"
    r"|github\.event\.pages\b[^}]*\.page_name"
    r"|github\.event\.(?:commits|head_commit)\b[^}]*\.(?:message|author\.(?:name|email))"
    r"|github\.event\.pull_request\.head\.(?:ref|label|repo\.default_branch)"
    r"|github\.event\.workflow_run\.(?:head_branch|display_title|head_commit\.(?:message|author\.(?:name|email)))"
)
_EXPR = re.compile(r"\$\{\{(.*?)\}\}", re.S)


@dataclass
class WorkflowIssue:
    rule_id: str
    message: str
    job: str | None = None
    line: int | None = None
    severity: str | None = None   # overrides the rule's level for this finding

    def to_dict(self) -> dict:
        rule = RULES.get(self.rule_id)
        return {
            **asdict(self),
            "title": rule.title if rule else "Workflow could not be read",
            "severity": self.severity or (rule.severity if rule else "error"),
            "docs": list(rule.docs) if rule else [],
        }


class _Lines:
    """Best-effort line numbers for YAML values (PyYAML drops them)."""

    def __init__(self, text: str):
        self.lines = text.splitlines()

    def find(self, needle: str, after: int = 0) -> int | None:
        if not needle:
            return None
        # Skip comment lines: a comment often mentions the same key or value.
        hits = [i for i, line in enumerate(self.lines) if needle in line and not line.lstrip().startswith("#")]
        later = [i for i in hits if i >= after - 1]
        if later or hits:
            return (later or hits)[0] + 1
        return None

    def key(self, name: str, after: int = 0) -> int | None:
        pat = re.compile(rf"^\s*['\"]?{re.escape(name)}['\"]?\s*:")
        for i in range(max(after - 1, 0), len(self.lines)):
            if pat.match(self.lines[i]):
                return i + 1
        return None


def _triggers(doc: dict) -> list[str]:
    on = doc.get("on", doc.get(True))  # PyYAML reads the bare key `on` as boolean True
    if isinstance(on, str):
        return [on]
    if isinstance(on, (list, dict)):
        return [str(t) for t in on]
    return []


def _labels(runs_on: object) -> list[str]:
    if isinstance(runs_on, str):
        return [runs_on]
    if isinstance(runs_on, list):
        return [str(x) for x in runs_on]
    if isinstance(runs_on, dict):
        return _labels(runs_on.get("labels")) + ([str(runs_on["group"])] if runs_on.get("group") else [])
    return []


def _images(job: dict) -> list[str]:
    out = []
    c = job.get("container")
    if isinstance(c, str):
        out.append(c)
    elif isinstance(c, dict) and c.get("image"):
        out.append(str(c["image"]))
    for svc in (job.get("services") or {}).values():
        if isinstance(svc, dict) and svc.get("image"):
            out.append(str(svc["image"]))
    return out


def _truthy(v: object) -> bool:
    return v is True or str(v).strip().lower() in ("true", "1", "yes")


def _envs(*maps: object):
    for m in maps:
        if isinstance(m, dict):
            yield from m.items()


def _mask(secret: str) -> str:
    return secret[:4] + "…" if len(secret) > 6 else "…"


def audit_workflow(text: str) -> list[WorkflowIssue]:
    """Return every workflow rule (GHA-001..016) the workflow breaks; an empty list means compliant."""
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as e:
        return [WorkflowIssue(PARSE_ERROR, f"not valid YAML: {e}".splitlines()[0])]
    if not isinstance(doc, dict):
        return [WorkflowIssue(PARSE_ERROR, "empty or not a YAML mapping")]

    L = _Lines(text)
    issues: list[WorkflowIssue] = []
    triggers = set(_triggers(doc))
    privileged = triggers & {"pull_request_target", "workflow_run"}

    # GHA-007: secrets anywhere in the file (comments included: they are just as public).
    for n, line in enumerate(L.lines, 1):
        for pat, kind in _SECRET_PATTERNS:
            m = pat.search(line)
            if m:
                issues.append(WorkflowIssue("GHA-007", f"{kind} in the file ({_mask(m.group(0))})", None, n))
                break

    if "pull_request_target" in triggers:
        issues.append(WorkflowIssue("GHA-003", "uses the pull_request_target trigger; use pull_request", None,
                                    L.find("pull_request_target")))
    for t in sorted(triggers & {"workflow_run", "issue_comment"}):
        issues.append(WorkflowIssue("GHA-011", f"triggered by {t}; it runs with secrets on events anyone can cause",
                                    None, L.find(t)))

    perms = doc.get("permissions")
    if "permissions" not in doc:
        issues.append(WorkflowIssue("GHA-002", "no top-level permissions; set `permissions: {}` or `contents: read`", None, 1))
    elif perms == "write-all":
        issues.append(WorkflowIssue("GHA-002", "top-level permissions are write-all", None, L.key("permissions")))
    if isinstance(perms, dict) and str(perms.get("id-token", "")).lower() == "write":
        issues.append(WorkflowIssue("GHA-016", "top-level `id-token: write`; grant it only to the job that needs it",
                                    None, L.find("id-token")))

    for k, v in _envs(doc.get("env")):
        if k == "ACTIONS_ALLOW_UNSECURE_COMMANDS" and _truthy(v):
            issues.append(WorkflowIssue("GHA-012", "ACTIONS_ALLOW_UNSECURE_COMMANDS is enabled", None, L.find(k)))

    for job_id, job in (doc.get("jobs") or {}).items():
        if not isinstance(job, dict):
            continue
        jl = L.key(str(job_id)) or 0
        if job.get("permissions") == "write-all":
            issues.append(WorkflowIssue("GHA-002", "job permissions are write-all", job_id, L.find("write-all", jl)))
        for k, v in _envs(job.get("env")):
            if k == "ACTIONS_ALLOW_UNSECURE_COMMANDS" and _truthy(v):
                issues.append(WorkflowIssue("GHA-012", "ACTIONS_ALLOW_UNSECURE_COMMANDS is enabled", job_id, L.find(k, jl)))

        if "uses" in job:  # reusable workflow call: no steps, no timeout allowed
            ref = str(job["uses"])
            if not ref.startswith("./") and not _PINNED.match(ref) and not _TAG_REQUIRED.match(ref):
                issues.append(WorkflowIssue("GHA-001", f"`{ref}` is not pinned to a commit SHA", job_id, L.find(ref, jl)))
            if job.get("secrets") == "inherit":
                issues.append(WorkflowIssue("GHA-013", "`secrets: inherit` passes every secret", job_id, L.find("inherit", jl)))
            continue

        if "timeout-minutes" not in job:
            issues.append(WorkflowIssue("GHA-006", "no timeout-minutes", job_id, jl or None))
        labels = [x.lower() for x in _labels(job.get("runs-on"))]
        if "self-hosted" in labels and triggers & _UNTRUSTED_TRIGGERS:
            issues.append(WorkflowIssue("GHA-010", "runs on a self-hosted runner and pull requests or comments can trigger it",
                                        job_id, L.find("self-hosted", jl)))
        for image in _images(job):
            if "@sha256:" not in image and "${{" not in image:
                issues.append(WorkflowIssue("GHA-009", f"image `{image}` is not pinned to a digest", job_id, L.find(image, jl)))

        for step in job.get("steps") or []:
            if not isinstance(step, dict):
                continue
            name = step.get("name") or step.get("uses") or "step"
            uses = str(step["uses"]) if step.get("uses") else None
            with_ = step.get("with") if isinstance(step.get("with"), dict) else {}
            if uses:
                sl = L.find(uses, jl)
                if uses.startswith("docker://"):
                    if "@sha256:" not in uses:
                        issues.append(WorkflowIssue("GHA-009", f"`{uses}` is not pinned to a digest", job_id, sl))
                elif not uses.startswith("./") and not _PINNED.match(uses) and not _TAG_REQUIRED.match(uses):
                    issues.append(WorkflowIssue("GHA-001", f"`{uses}` is not pinned to a commit SHA", job_id, sl))
                action, _, ref = uses.partition("@")
                m = re.fullmatch(r"v(\d+)(?:\.\d+)*", ref)
                if m and action.lower() in _MIN_MAJOR and int(m.group(1)) < _MIN_MAJOR[action.lower()]:
                    issues.append(WorkflowIssue("GHA-015", f"`{uses}` is deprecated; use {action}@v{_MIN_MAJOR[action.lower()]} or later",
                                                job_id, sl))
                if action == "actions/checkout":
                    persist = with_.get("persist-credentials")
                    if persist is not False and str(persist).lower() != "false":
                        issues.append(WorkflowIssue("GHA-005", "actions/checkout without persist-credentials: false", job_id, sl))
                    if privileged and _PRIVILEGED_CHECKOUT.search(str(with_.get("ref", ""))):
                        issues.append(WorkflowIssue("GHA-014", f"checks out pull request code in a {'/'.join(sorted(privileged))} workflow",
                                                    job_id, L.find("ref:", sl or jl)))
            for k, v in _envs(step.get("env")):
                if k == "ACTIONS_ALLOW_UNSECURE_COMMANDS" and _truthy(v):
                    issues.append(WorkflowIssue("GHA-012", "ACTIONS_ALLOW_UNSECURE_COMMANDS is enabled", job_id, L.find(k, jl)))
            run = step.get("run")
            if isinstance(run, str):
                first = run.strip().splitlines()[0] if run.strip() else ""
                rl = L.find(first, jl)
                exprs = [e.strip() for e in _EXPR.findall(run)]
                bad = next((m.group(0) for e in exprs for m in [_UNTRUSTED_EXPR.search(e)] if m), None)
                if bad:
                    issues.append(WorkflowIssue("GHA-004", f"`{name}` puts untrusted input `{bad}` into run:; "
                                                "pass it through env:", job_id, rl))
                elif exprs:
                    issues.append(WorkflowIssue("GHA-004", f"`{name}` uses `${{{{ {exprs[0]} }}}}` inside run: (not attacker-"
                                                "controlled; passing it through env: is hardening)", job_id, rl, "warning"))
                m = _PIPE_TO_SHELL.search(run)
                if m:
                    issues.append(WorkflowIssue("GHA-008", f"`{m.group(0).strip()}` runs a remote script without verifying it",
                                                job_id, L.find(m.group(0).strip()[:30], jl) or rl))
                if privileged and re.search(r"\bgh\s+pr\s+checkout\b|git\s+fetch\b[^\n]*pull/", run):
                    issues.append(WorkflowIssue("GHA-014", f"`{name}` fetches pull request code in a privileged workflow", job_id, rl))
    return issues


# ---------- whole repository ----------

WORKFLOW_DIR = ".github/workflows"
DEPENDABOT_FILES = (".github/dependabot.yml", ".github/dependabot.yaml")
RENOVATE_FILES = ("renovate.json", "renovate.json5", ".github/renovate.json", ".github/renovate.json5",
                  ".gitlab/renovate.json", ".renovaterc", ".renovaterc.json", ".renovaterc.json5")
CODEOWNERS_FILES = ("CODEOWNERS", ".github/CODEOWNERS", "docs/CODEOWNERS")


def read_local(root) -> dict[str, str]:
    """The guardrail files of a local repository checkout ({repo-relative path: text})."""
    from pathlib import Path

    root = Path(root)
    out = {}
    candidates = list((root / WORKFLOW_DIR).glob("*.y*ml")) + [root / p for p in (*DEPENDABOT_FILES, *RENOVATE_FILES, *CODEOWNERS_FILES)]
    for f in candidates:
        rel = f.relative_to(root).as_posix()
        if f.is_file() and is_guardrail_file(rel):
            out[rel] = f.read_text(encoding="utf-8", errors="replace")
    return out


def is_guardrail_file(path: str) -> bool:
    """Files a repository audit needs (used to fetch only these from GitHub)."""
    p = PurePosixPath(path)
    if p.parent.as_posix() == WORKFLOW_DIR and p.suffix in (".yml", ".yaml"):
        return True
    return path in DEPENDABOT_FILES or path in RENOVATE_FILES or path in CODEOWNERS_FILES


@dataclass
class RepoAudit:
    workflows: list[dict] = field(default_factory=list)   # {"path", "ok", "issues": [...]}
    repository: list[dict] = field(default_factory=list)  # repository-level issues
    summary: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def _dependabot_covers_actions(text: str) -> bool:
    try:
        cfg = yaml.safe_load(text) or {}
    except yaml.YAMLError:
        return False
    return any(isinstance(u, dict) and u.get("package-ecosystem") == "github-actions" for u in cfg.get("updates") or [])


def _codeowners_cover_workflows(text: str) -> bool:
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 2:  # a pattern without owners un-assigns ownership
            continue
        pattern = parts[0]
        if pattern in ("*", "/*", "**", "/**") or pattern.lstrip("/").startswith(".github"):
            return True
    return False


def audit_repository(files: dict[str, str]) -> RepoAudit:
    """Audit a repository given its files ({repo-relative path: text}); only guardrail files are used."""
    out = RepoAudit()
    workflows = sorted(p for p in files if PurePosixPath(p).parent.as_posix() == WORKFLOW_DIR
                       and PurePosixPath(p).suffix in (".yml", ".yaml"))
    for path in workflows:
        issues = [i.to_dict() for i in audit_workflow(files[path])]
        out.workflows.append({"path": path, "ok": not issues, "issues": issues})

    if workflows:
        dependabot = next((files[p] for p in DEPENDABOT_FILES if p in files), None)
        renovate = any(p in files for p in RENOVATE_FILES)
        if not renovate and not (dependabot and _dependabot_covers_actions(dependabot)):
            msg = ("Dependabot is configured but not for github-actions" if dependabot
                   else "no Dependabot or Renovate configuration")
            out.repository.append(WorkflowIssue("GHA-017", msg, None, None).to_dict()
                                  | {"path": next((p for p in DEPENDABOT_FILES if p in files), DEPENDABOT_FILES[0])})
        owners = [p for p in CODEOWNERS_FILES if p in files]
        if not owners:
            out.repository.append(WorkflowIssue("GHA-018", "no CODEOWNERS file").to_dict() | {"path": CODEOWNERS_FILES[1]})
        elif not _codeowners_cover_workflows(files[owners[0]]):
            out.repository.append(WorkflowIssue("GHA-018", "CODEOWNERS has no entry covering .github/workflows").to_dict()
                                  | {"path": owners[0]})

    all_issues = [i for w in out.workflows for i in w["issues"]] + out.repository
    out.summary = {
        "workflows": len(workflows),
        "compliant_workflows": sum(w["ok"] for w in out.workflows),
        "issues": len(all_issues),
        "errors": sum(i["severity"] == "error" for i in all_issues),
        "warnings": sum(i["severity"] == "warning" for i in all_issues),
        "by_rule": {r: n for r in RULES if (n := sum(i["rule_id"] == r for i in all_issues))},
        "rules_checked": len(RULES),
    }
    return out
