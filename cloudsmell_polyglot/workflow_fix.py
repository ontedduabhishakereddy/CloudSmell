"""Automatic fixes for GitHub Actions guardrail findings (see workflow_audit.py).

Deterministic text edits, no LLM. Each fix edits only the lines it needs, so
comments and formatting stay as they were. After every rule's edits the file
must still be valid YAML, the rule's findings must go down and no new finding
may appear (the file is audited again); otherwise that rule's edits are dropped.

Fixed automatically:
  GHA-001  pin actions and reusable workflows to the commit SHA of their tag (`@<sha> # v4.2.2`)
  GHA-015  upgrade deprecated official actions to their latest release, pinned
  GHA-002  add top-level `permissions: contents: read`, and job-level scopes for jobs that write
  GHA-004  move ${{ }} expressions out of run: scripts into env: variables
  GHA-005  add `persist-credentials: false` to actions/checkout (unless the job pushes with git)
  GHA-006  add `timeout-minutes` to every job
  GHA-012  remove ACTIONS_ALLOW_UNSECURE_COMMANDS
  GHA-017  add a github-actions entry to .github/dependabot.yml (creating it if needed)
  GHA-018  add a CODEOWNERS entry for .github/workflows/ (when the code owner is given)
Everything else needs a human decision and is reported with the reason.

Tags are resolved with git's public smart-HTTP endpoint (the same request
`git ls-remote` makes), which is not subject to the GitHub REST API rate limit.
"""

from __future__ import annotations

import base64
import difflib
import os
import re
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import PurePosixPath

import yaml
from yaml.nodes import MappingNode, ScalarNode, SequenceNode

from . import workflow_audit as wa

DEFAULT_TIMEOUT_MINUTES = 30

# What the automatic fix does, per rule (also used in pull request texts and docs/guardrails.md).
AUTO_FIX = {
    "GHA-001": "Pins the action or reusable workflow to the full commit SHA of its tag, keeping the version in a comment "
               "(`@<sha> # v4.2.2`).",
    "GHA-002": "Adds top-level `permissions: contents: read`, and gives each job that writes (git push, releases, pull "
               "requests, issues, code scanning, Pages, cloud login) its own `permissions:` with the scopes it needs. "
               "Actions that are handed the token are looked up in a list of known actions; the fix is skipped when a "
               "job's needs cannot be known (an unlisted action or script gets the token, github-script, gh api, remote "
               "reusable workflows).",
    "GHA-004": "Moves each `${{ }}` expression into the step's `env:` and uses the variable in the script, keeping the "
               "shell's quoting. Skipped for quoted heredocs, quoted YAML scripts and other shells.",
    "GHA-005": "Adds `persist-credentials: false` to actions/checkout. Skipped when the job pushes with git.",
    "GHA-006": "Adds `timeout-minutes` (30 by default, can be changed) to every job that has none.",
    "GHA-012": "Removes ACTIONS_ALLOW_UNSECURE_COMMANDS.",
    "GHA-015": "Upgrades the deprecated official action to its latest release and pins it; inputs the new version no longer "
               "accepts are flagged for review.",
    "GHA-017": "Adds a `github-actions` entry to .github/dependabot.yml (creating the file if needed).",
    "GHA-018": "Adds `/.github/workflows/ <owners>` to CODEOWNERS when the code owner is given.",
}
AUTO_RULES = tuple(AUTO_FIX)

MANUAL = {
    wa.PARSE_ERROR: "The file is not valid YAML; correct it first.",
    "GHA-003": "Changing the trigger changes when the workflow runs and what it can do; review it by hand (see GHA-014).",
    "GHA-007": "Revoke the secret, store it in the repository's encrypted secrets and use ${{ secrets.NAME }}; only the owner can do this.",
    "GHA-008": "Download a fixed version and verify its checksum instead of piping a script into the shell; do this by hand.",
    "GHA-009": "Look up the image's digest in its registry and pin it as image@sha256:…",
    "GHA-010": "Moving to GitHub-hosted runners or restricting the trigger is an infrastructure decision.",
    "GHA-011": "Check by hand that the workflow does not trust data from the triggering run or comment.",
    "GHA-013": "Replace `secrets: inherit` with only the secrets the called workflow uses.",
    "GHA-014": "Running pull request code with secrets must be redesigned by hand (split it into an unprivileged workflow).",
    "GHA-016": "Move `id-token: write` to the permissions of the jobs that log in to the cloud.",
    "GHA-018": "Name the GitHub user or team that should review workflow changes (e.g. @my-org/platform): in the box "
               "under Results on the Fix page, or with --codeowners on the command line.",
}

READY_MESSAGE = "Workflow fixes are ready for review"
NOTHING_FIXED_MESSAGE = "No workflow issue could be fixed automatically"


class ResolveError(Exception):
    pass


# ---------------------------------------------------------------- tag resolution

_SEMVER = re.compile(r"v?(\d+)(?:\.(\d+))?(?:\.(\d+))?")


def _version(tag: str) -> tuple[int, int, int, int] | None:
    """(major, minor, patch, number of parts) for a stable version tag, else None."""
    m = _SEMVER.fullmatch(tag)
    if not m:
        return None
    parts = m.groups()
    return int(parts[0]), int(parts[1] or 0), int(parts[2] or 0), sum(p is not None for p in parts)


def parse_refs(data: bytes) -> dict[str, str]:
    """Refs from a git smart-HTTP `info/refs` response: {"refs/tags/v4": commit sha} (annotated tags peeled)."""
    out: dict[str, str] = {}
    i = 0
    while i + 4 <= len(data):
        try:
            n = int(data[i:i + 4], 16)
        except ValueError:
            break
        if n == 0:
            i += 4
            continue
        line = data[i + 4:i + n].split(b"\0")[0].decode("utf-8", "replace").strip()
        i += n
        if line.startswith("#") or " " not in line:
            continue
        sha, ref = line.split(" ", 1)
        if ref.endswith("^{}"):
            out[ref[:-3]] = sha  # the commit an annotated tag points to
        elif ref not in out:
            out[ref] = sha
    return out


class RefResolver:
    """Resolves action tags to commit SHAs (cached per repository)."""

    def __init__(self, token: str | None = None, fetch_refs=None, fetch_file=None, timeout: float = 20):
        self.token = token if token is not None else (os.environ.get("GITHUB_TOKEN") or "").strip() or None
        self.timeout = timeout
        self._fetch_refs = fetch_refs or self._http_refs
        self._fetch_file = fetch_file or self._http_file
        self._refs: dict[str, dict[str, str]] = {}

    def _get(self, url: str, auth: bool) -> bytes:
        req = urllib.request.Request(url, headers={"User-Agent": "cloudcostguard"})
        if auth and self.token:
            cred = base64.b64encode(f"x-access-token:{self.token}".encode()).decode()
            req.add_header("Authorization", f"Basic {cred}")
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # noqa: S310 (fixed https host)
            return resp.read(16_000_000)

    def _http_refs(self, repo: str) -> bytes:
        return self._get(f"https://github.com/{repo}.git/info/refs?service=git-upload-pack", auth=True)

    def _http_file(self, repo: str, sha: str, path: str) -> str | None:
        try:
            return self._get(f"https://raw.githubusercontent.com/{repo}/{sha}/{path}", auth=False).decode("utf-8", "replace")
        except (urllib.error.URLError, OSError):
            return None

    def refs(self, repo: str) -> dict[str, str]:
        if repo not in self._refs:
            try:
                self._refs[repo] = parse_refs(self._fetch_refs(repo))
            except urllib.error.HTTPError as e:
                raise ResolveError(f"cannot read the tags of {repo} (HTTP {e.code})") from None
            except (urllib.error.URLError, OSError) as e:
                raise ResolveError(f"cannot reach GitHub to read the tags of {repo} ({e})") from None
        if not self._refs[repo]:
            raise ResolveError(f"{repo} has no tags or branches (or it is private and no GITHUB_TOKEN is set)")
        return self._refs[repo]

    def _tags(self, repo: str) -> dict[str, str]:
        return {r[len("refs/tags/"):]: s for r, s in self.refs(repo).items() if r.startswith("refs/tags/")}

    def pin(self, repo: str, ref: str) -> tuple[str, str]:
        """(commit sha, label for the comment) for a tag or branch of `repo`."""
        tags = self._tags(repo)
        if ref in tags:
            sha = tags[ref]
            same = [t for t, s in tags.items() if s == sha and _version(t)]
            # The most specific version tag on the same commit: "v4" -> "v4.2.2".
            label = max(same, key=lambda t: (_version(t)[3], _version(t)[:3]), default=ref)  # type: ignore[index]
            return sha, label
        heads = {r[len("refs/heads/"):]: s for r, s in self.refs(repo).items() if r.startswith("refs/heads/")}
        if ref in heads:
            return heads[ref], ref
        raise ResolveError(f"{repo} has no tag or branch `{ref}`")

    def latest(self, repo: str) -> tuple[str, str]:
        """(tag, commit sha) of the newest stable release tag."""
        versions = [(v, t) for t, s in self._tags(repo).items() if (v := _version(t))]
        if not versions:
            raise ResolveError(f"{repo} has no version tags")
        _, tag = max(versions, key=lambda x: (x[0][:3], x[0][3]))
        return tag, self._tags(repo)[tag]

    def inputs(self, repo: str, sha: str, subpath: str) -> set[str] | None:
        """The inputs an action accepts at this commit (None if its action.yml cannot be read)."""
        for name in ("action.yml", "action.yaml"):
            text = self._fetch_file(repo, sha, f"{subpath}/{name}" if subpath else name)
            if text:
                try:
                    meta = yaml.safe_load(text) or {}
                except yaml.YAMLError:
                    return None
                return set((meta.get("inputs") or {}).keys()) if isinstance(meta, dict) else None
        return None


# ---------------------------------------------------------------- result model (same shape as oracle.autofix)

@dataclass
class Issue:
    id: int
    file: str
    line: int
    rule_id: str
    message: str
    severity: str
    status: str = "pending"  # pending | fixing | fixed | not_fixed
    reason: str | None = None  # why it was not fixed, or a note to check for a fixed issue
    job: str | None = None


@dataclass
class FileFix:
    path: str
    original: str
    status: str = "pending"  # pending | fixing | fixed | partial | failed | skipped
    attempts: int = 0
    message: str | None = None
    fixed: str | None = None
    diff: str = ""


@dataclass
class FixState:
    files: list[FileFix] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    current: str | None = None
    done: bool = False
    message: str | None = None
    verification: str = "guardrails"

    def to_dict(self) -> dict:
        counts = Counter(i.status for i in self.issues)
        return {
            "kind": "guardrails",
            "files": [asdict(f) for f in self.files],
            "issues": [asdict(i) for i in self.issues],
            "current": self.current,
            "done": self.done,
            "message": self.message,
            "verification": self.verification,
            "summary": {
                "total": len(self.issues),
                "fixed": counts["fixed"],
                "not_fixed": counts["not_fixed"],
                "pending": counts["pending"] + counts["fixing"],
                "files_changed": sum(1 for f in self.files if f.fixed is not None),
            },
        }


# ---------------------------------------------------------------- YAML helpers

@dataclass
class Note:
    rule: str
    job: str | None
    match: str | None  # text the finding's message must contain (None: any finding of the rule in the job)
    text: str


class _Edits:
    """Line edits applied together, so line numbers from one parse stay valid."""

    def __init__(self, text: str):
        self.nl = "\r\n" if "\r\n" in text else "\n"
        self.lines = text.split(self.nl)
        self.before: dict[int, list[str]] = defaultdict(list)
        self.after: dict[int, list[str]] = defaultdict(list)
        self.replace: dict[int, str] = {}
        self.delete: set[int] = set()

    def apply(self) -> str:
        out: list[str] = []
        for i, line in enumerate(self.lines):
            out += self.before.get(i, [])
            if i not in self.delete:
                out.append(self.replace.get(i, line))
            out += self.after.get(i, [])
        return self.nl.join(out)


def _get(node, key: str):
    if isinstance(node, MappingNode):
        for k, v in node.value:
            if isinstance(k, ScalarNode) and k.value == key:
                return k, v
    return None, None


def _items(node) -> list:
    return [(k, v) for k, v in node.value if isinstance(k, ScalarNode)] if isinstance(node, MappingNode) else []


def _jobs(root) -> list[tuple[str, ScalarNode, MappingNode]]:
    _, jobs = _get(root, "jobs")
    return [(k.value, k, v) for k, v in _items(jobs) if isinstance(v, MappingNode)]


def _steps(job) -> list[MappingNode]:
    _, steps = _get(job, "steps")
    return [s for s in steps.value if isinstance(s, MappingNode)] if isinstance(steps, SequenceNode) else []


def _last_line(node) -> int:
    """Last line a node's text uses (PyYAML's end mark is just past it)."""
    end = node.end_mark
    return end.line - 1 if end.column == 0 and end.line > node.start_mark.line else end.line


def _indent_unit(root) -> int:
    jobs_k, jobs = _get(root, "jobs")
    if jobs_k is not None and isinstance(jobs, MappingNode) and jobs.value:
        unit = jobs.value[0][0].start_mark.column - jobs_k.start_mark.column
        if unit > 0:
            return unit
    return 2


def _block(node) -> bool:
    return isinstance(node, MappingNode) and not node.flow_style


def _keys(issues) -> Counter:
    return Counter((i.rule_id, i.job, i.message) for i in issues)


@dataclass
class _Ctx:
    resolver: RefResolver
    timeout: int
    unit: int = 2
    workflows: dict[str, str] = field(default_factory=dict)  # the repository's other workflows, for reusable calls
    # Findings the user removed from the fix: {(rule, 1-based line in the current text)}; fixers leave them alone.
    skip: set[tuple[str, int]] = field(default_factory=set)
    skip_issues: list = field(default_factory=list)  # the same findings as the audit reports them now

    def skipped(self, rules, *lines: int, job: str | None = "", needle: str | None = None) -> bool:
        """True if a removed finding of `rules` is at one of `lines`, or (when `job` is given) belongs to that job
        (and mentions `needle`). Matching by job as well keeps a removed finding unfixed even when the audit and
        the fixer see its line differently; it can leave a twin finding in the same job unfixed too."""
        if any((r, n) in self.skip for r in rules for n in lines):
            return True
        return job != "" and any(i.rule_id in rules and i.job == job and (needle is None or needle in i.message)
                                 for i in self.skip_issues)


SKIPPED_REASON = "removed from this fix by you"


# ---------------------------------------------------------------- rule fixers (text -> text, notes, infos)

_WRITE_HINT = re.compile(
    r"git\s+push|\bgh\s+(?:pr|release|issue|api|workflow|label|repo|run)\b|GITHUB_TOKEN|github\.token|"
    r"actions/github-script|create-pull-request|action-gh-release|actions/create-release|release-action|"
    r"actions/stale|actions/labeler|release-please|upload-sarif|deploy-pages|configure-pages|role-to-assume|"
    r"azure/login|google-github-actions/auth|fetch-metadata|id-token|git-auto-commit|gh-action-pypi-publish|"
    r"changesets/action|semantic-release", re.I)
_PUSH_HINT = re.compile(r"git\s+push|git\s+commit|create-pull-request|git-auto-commit|changesets/action|"
                        r"semantic-release|release-please|git\s+tag\b", re.I)


def _fix_pins(text: str, ctx: _Ctx):
    root = yaml.compose(text)
    ed, notes, infos = _Edits(text), [], []
    targets = []
    for name, _, job in _jobs(root):
        uk, uv = _get(job, "uses")
        if isinstance(uv, ScalarNode):
            targets.append((name, uv, None))
        for step in _steps(job):
            uk, uv = _get(step, "uses")
            if isinstance(uv, ScalarNode):
                targets.append((name, uv, step))
    for name, uv, step in targets:
        uses = uv.value.strip()
        if (uses.startswith(("./", "docker://")) or "@" not in uses or "${{" in uses
                or wa._PINNED.match(uses) or wa._TAG_REQUIRED.match(uses)):
            continue
        action, _, ref = uses.partition("@")
        parts = action.split("/")
        repo, sub = "/".join(parts[:2]), "/".join(parts[2:])
        m = re.fullmatch(r"v(\d+)(?:\.\d+)*", ref)
        deprecated = bool(m) and action.lower() in wa._MIN_MAJOR and int(m.group(1)) < wa._MIN_MAJOR[action.lower()]
        line_no = uv.start_mark.line
        if ctx.skipped(("GHA-001", "GHA-015"), line_no + 1, job=name, needle=f"`{uses}`"):
            reason = "left as it is, because you removed a finding on the same line from this fix"
            notes += [Note("GHA-001", name, uses, reason), Note("GHA-015", name, uses, reason)]
            continue
        line = ed.lines[line_no]
        start, end = uv.start_mark.column, uv.end_mark.column
        rest = line[end:]
        if uv.end_mark.line != line_no or (rest.strip() and not rest.strip().startswith("#")):
            reason = "`uses:` is not on a line of its own (flow style); pin it by hand"
            notes += [Note("GHA-001", name, uses, reason), Note("GHA-015", name, uses, reason)]
            continue
        try:
            if deprecated:
                label, sha = ctx.resolver.latest(repo)
            else:
                sha, label = ctx.resolver.pin(repo, ref)
        except ResolveError as e:
            notes += [Note("GHA-001", name, uses, str(e)), Note("GHA-015", name, uses, str(e))]
            continue
        if deprecated:
            msg = f"upgraded {ref} → {label}; a new major version can change inputs and behaviour, check its release notes"
            if step is not None:
                _, with_ = _get(step, "with")
                given = {k.value for k, _ in _items(with_)}
                accepted = ctx.resolver.inputs(repo, sha, sub)
                unknown = sorted(given - accepted) if accepted is not None else []
                if unknown:
                    msg = (f"upgraded {ref} → {label}; check the inputs: "
                           + ", ".join(f"`{u}`" for u in unknown) + f" {'is' if len(unknown) == 1 else 'are'} not accepted by {label}")
            infos.append(Note("GHA-015", name, uses, msg))
        quote = line[start] if line[start:start + 1] in ("'", '"') else ""
        ed.replace[line_no] = f"{line[:start]}{quote}{action}@{sha}{quote} # {label}"
    return ed.apply(), notes, infos


# What a job needs from the token, read from what it runs: (pattern, {scope: level}).
_SCOPE_HINTS = [
    (r"git\s+push|git\s+commit|git\s+tag\b|git-auto-commit|semantic-release|action-gh-release|actions/create-release|"
     r"release-action|\bgh\s+release\b", {"contents": "write"}),
    (r"create-pull-request|changesets/action|release-please", {"contents": "write", "pull-requests": "write"}),
    (r"\bgh\s+pr\b|actions/labeler", {"pull-requests": "write"}),
    (r"\bgh\s+(?:issue|label)\b", {"issues": "write"}),
    (r"actions/stale", {"issues": "write", "pull-requests": "write"}),
    (r"upload-sarif", {"security-events": "write", "actions": "read"}),
    (r"deploy-pages", {"pages": "write", "id-token": "write"}),
    (r"configure-pages", {"pages": "write"}),
    (r"role-to-assume|gh-action-pypi-publish|workload_identity_provider", {"id-token": "write"}),
    (r"fetch-metadata", {"pull-requests": "read"}),
]
# The token is used, but what for cannot be read from the workflow: left to a person.
_UNKNOWN_HINT = re.compile(r"actions/github-script|\bgh\s+(?:api|workflow|run|repo)\b", re.I)
_TOKEN_HINT = re.compile(r"GITHUB_TOKEN|github\.token", re.I)
_LEVEL = {"none": 0, "read": 1, "write": 2}
_REMOTE_REUSABLE = re.compile(r"^[\w.-]+/[\w.-]+/\.github/workflows/")


def _merge(scopes: dict[str, str], more: dict[str, str]) -> None:
    for k, v in more.items():
        if _LEVEL.get(v, 0) > _LEVEL.get(scopes.get(k, "none"), 0):
            scopes[k] = v


# Actions that are handed the token, with the scopes their documentation says they need. A job that gives the
# token to an action not listed here (or to a script) is left alone, because its needs cannot be known.
KNOWN_TOKEN_ACTIONS: dict[str, dict[str, str]] = {
    "actions/checkout": {},
    "actions/setup-node": {}, "actions/setup-python": {}, "actions/setup-go": {}, "actions/setup-java": {},
    "actions/setup-dotnet": {},
    "microsoft/richcodenavindexer": {},  # "repo-token: required input to get access to the repo"
    "actions/labeler": {"pull-requests": "write"},
    "actions/stale": {"issues": "write", "pull-requests": "write"},
    "actions/dependency-review-action": {"pull-requests": "write"},
    "actions/first-interaction": {"issues": "write", "pull-requests": "write"},
    "actions/add-to-project": {},
    "dependabot/fetch-metadata": {"pull-requests": "read"},
    "github/codeql-action": {"security-events": "write", "actions": "read"},
    "agilepathway/pull-request-label-checker": {"pull-requests": "read"},
    "amannn/action-semantic-pull-request": {"pull-requests": "read"},
    "chinthakagodawita/autoupdate-action": {"contents": "write", "pull-requests": "write"},
    "flowwer-dev/pull-request-stats": {"pull-requests": "write"},
    "luizm/action-sh-checker": {"pull-requests": "write"},
    "crazy-max/ghaction-github-labeler": {"issues": "write"},
    "peter-evans/create-or-update-comment": {"issues": "write", "pull-requests": "write"},
    "peter-evans/create-pull-request": {"contents": "write", "pull-requests": "write"},
    "peter-evans/enable-pull-request-automerge": {"pull-requests": "write"},
    "marocchino/sticky-pull-request-comment": {"pull-requests": "write"},
    "thollander/actions-comment-pull-request": {"pull-requests": "write"},
    "softprops/action-gh-release": {"contents": "write"},
    "ncipollo/release-action": {"contents": "write"},
    "googleapis/release-please-action": {"contents": "write", "pull-requests": "write"},
    "changesets/action": {"contents": "write", "pull-requests": "write"},
    "stefanzweifel/git-auto-commit-action": {"contents": "write"},
    "enricomi/publish-unit-test-result-action": {"checks": "write", "pull-requests": "write"},
    "dorny/test-reporter": {"checks": "write"},
    "docker/login-action": {"packages": "write"},
    "codecov/codecov-action": {},
}


def _action_name(uses: str) -> str:
    name = uses.strip().removeprefix("docker://").split("@")[0].lower()
    return name.split(":")[0] if uses.strip().startswith("docker://") else name


def _known_action(uses: str) -> dict[str, str] | None:
    name = _action_name(uses)
    for known, scopes in KNOWN_TOKEN_ACTIONS.items():
        if name == known or name.startswith(known + "/"):
            return scopes
    return None


def _infer_scopes(body: str, job=None, lines: list[str] | None = None) -> tuple[dict[str, str], str | None, list[str]]:
    """What a job needs from the token: (scopes, why it cannot be told or None, known actions given the token).
    Without `job`, only the text is read (used for called reusable workflows)."""
    scopes: dict[str, str] = {}
    for pat, need in _SCOPE_HINTS:
        if re.search(pat, body, re.I):
            _merge(scopes, need)
    if re.search(r"azure/login", body, re.I) and re.search(r"client-id", body, re.I) and not re.search(r"\bcreds\s*:", body):
        _merge(scopes, {"id-token": "write"})
    if re.search(r"google-github-actions/auth", body, re.I) and not re.search(r"credentials_json", body):
        _merge(scopes, {"id-token": "write"})
    m = _UNKNOWN_HINT.search(body)
    if m:
        return scopes, f"it uses `{m.group(0)}`, so the scopes it needs cannot be read from the file", []
    if job is None or lines is None:
        return scopes, None, []
    _, env = _get(job, "env")
    job_env_token = env is not None and bool(_TOKEN_HINT.search("\n".join(lines[env.start_mark.line:_last_line(env) + 1])))
    used: list[str] = []
    for step in _steps(job):
        text = "\n".join(lines[step.start_mark.line:_last_line(step) + 1])
        if not (job_env_token or _TOKEN_HINT.search(text)):
            continue
        _, uv = _get(step, "uses")
        if isinstance(uv, ScalarNode):
            known = _known_action(uv.value)
            if known is not None:
                _merge(scopes, known)
                used.append(_action_name(uv.value))
            elif not any(re.search(pat, uv.value, re.I) for pat, _ in _SCOPE_HINTS):
                return scopes, (f"it passes the token to `{_action_name(uv.value)}`, and what that action needs is not "
                                "known"), []
        elif not any(re.search(pat, text, re.I) for pat, _ in _SCOPE_HINTS):
            return scopes, "a script in it uses the token for something other than git push, releases or pull requests", []
    return scopes, None, used


def _declared(root) -> tuple[dict[str, str], bool]:
    """Permissions a (called) workflow declares anywhere: merged scopes, and whether it declares any."""
    found, scopes = False, {}
    blocks = [_get(root, "permissions")[1]] + [_get(j, "permissions")[1] for _, _, j in _jobs(root)]
    for b in blocks:
        if b is None:
            continue
        found = True
        if isinstance(b, ScalarNode) and b.value in ("write-all", "read-all"):
            return {"*": b.value}, True
        for k, v in _items(b):
            if isinstance(v, ScalarNode):
                _merge(scopes, {k.value: v.value})
    return scopes, found


def _called_scopes(uses: str, ctx: _Ctx) -> tuple[dict[str, str], str | None]:
    """Scopes a reusable-workflow job needs, from the called workflow, or why it cannot be told."""
    if _REMOTE_REUSABLE.match(uses):
        return {}, f"it calls the reusable workflow {uses.split('@')[0]}, whose needs are not visible here"
    path = uses.removeprefix("./").split("@")[0]
    text = ctx.workflows.get(path)
    if text is None:
        return {}, f"it calls {path}, which was not part of the check"
    try:
        root = yaml.compose(text)
    except yaml.YAMLError:
        return {}, f"it calls {path}, which is not valid YAML"
    scopes, found = _declared(root)
    if "*" in scopes:
        return {}, f"it calls {path}, which asks for {scopes['*']}"
    if found:
        return scopes, None
    scopes, unknown, _ = _infer_scopes(text)
    if unknown is None and _TOKEN_HINT.search(text):
        unknown = "the token"
    return scopes, (f"it calls {path}, which uses {unknown} without declaring permissions" if unknown else None)


def _fix_permissions(text: str, ctx: _Ctx):
    root = yaml.compose(text)
    notes: list[Note] = []
    infos: list[Note] = []
    pk, pv = _get(root, "permissions")
    if isinstance(pv, ScalarNode) and pv.value == "write-all":
        notes.append(Note("GHA-002", None, "top-level", "top-level permissions are write-all; replace them with the scopes the jobs need"))
    for name, _, job in _jobs(root):
        _, jpv = _get(job, "permissions")
        if isinstance(jpv, ScalarNode) and jpv.value == "write-all":
            notes.append(Note("GHA-002", name, None, "job permissions are write-all; replace them with the scopes this job needs"))
    jobs_k, _ = _get(root, "jobs")
    if pk is not None or jobs_k is None or ctx.skipped(("GHA-002",), 1):
        return text, notes, []
    lines = text.splitlines()
    ed = _Edits(text)
    blocked, given, readonly = [], [], []
    for name, k, job in _jobs(root):
        if _get(job, "permissions")[0] is not None:
            continue
        _, uv = _get(job, "uses")
        if isinstance(uv, ScalarNode):
            scopes, why = _called_scopes(uv.value.strip(), ctx)
            uses_token = bool(scopes)
        else:
            scopes, why, used = _infer_scopes("\n".join(lines[k.start_mark.line:_last_line(job) + 1]), job, lines)
            uses_token = bool(used)
        if why:
            blocked.append(f"`{name}`: {why}")
            continue
        if scopes:
            if not _block(job) or not job.value:
                blocked.append(f"`{name}`: the job is written in flow style ({{…}})")
                continue
            scopes = {"contents": "read", **scopes} if "contents" not in scopes else scopes
            col = job.value[0][0].start_mark.column
            ed.before[job.value[0][0].start_mark.line] += (
                [f"{' ' * col}permissions:"] + [f"{' ' * (col + ctx.unit)}{s}: {lvl}" for s, lvl in sorted(scopes.items())])
            given.append(f"`{name}` ({', '.join(f'{s}: {lvl}' for s, lvl in sorted(scopes.items()))})")
        elif uses_token:
            readonly.append(f"`{name}` ({', '.join(f'`{u}`' for u in dict.fromkeys(used))})")
    if blocked:
        notes.append(Note("GHA-002", None, "no top-level", "not changed, because a job could lose access it needs: "
                          + "; ".join(blocked[:3]) + (" …" if len(blocked) > 3 else "")
                          + ". Give that job its own `permissions:` with the scopes it needs, then fix again"))
        return text, notes, []
    msg = []
    if given:
        msg.append("these jobs were given their own permissions, from what they run: " + ", ".join(given)
                   + "; check that these are the scopes they need")
    if readonly:
        msg.append(", ".join(readonly) + " pass" + ("es" if len(readonly) == 1 else "")
                   + " the token only to actions that read the repository, so read access (contents: read) is enough")
    if msg:
        infos.append(Note("GHA-002", None, "no top-level", ". ".join(m[0].upper() + m[1:] for m in msg) + "."))
    at = jobs_k.start_mark.line
    while at > 0 and ed.lines[at - 1].lstrip().startswith("#"):  # keep a comment above `jobs:` with it
        at -= 1
    ed.before[at] += ["permissions:", f"{' ' * ctx.unit}contents: read", ""]
    return ed.apply(), notes, infos


def _fix_timeouts(text: str, ctx: _Ctx):
    root = yaml.compose(text)
    ed, notes = _Edits(text), []
    for name, jk, job in _jobs(root):
        if _get(job, "uses")[0] is not None or _get(job, "timeout-minutes")[0] is not None or not job.value:
            continue
        if ctx.skipped(("GHA-006",), jk.start_mark.line + 1, job=name):
            continue
        if not _block(job):
            notes.append(Note("GHA-006", name, None, "the job is written in flow style ({…}); add timeout-minutes by hand"))
            continue
        first = job.value[0][0]
        entry = f"{' ' * first.start_mark.column}timeout-minutes: {ctx.timeout}"
        rk, rv = _get(job, "runs-on")
        if rk is not None and isinstance(rv, ScalarNode) and rv.end_mark.line == rk.start_mark.line:
            ed.after[rk.start_mark.line].append(entry)
        else:
            ed.before[first.start_mark.line].append(entry)
    return ed.apply(), notes, []


def _fix_checkout(text: str, ctx: _Ctx):
    root = yaml.compose(text)
    ed, notes = _Edits(text), []
    for name, k, job in _jobs(root):
        body = "\n".join(ed.lines[k.start_mark.line:_last_line(job) + 1])
        pushes = _PUSH_HINT.search(body)
        for step in _steps(job):
            uk, uv = _get(step, "uses")
            if not isinstance(uv, ScalarNode) or uv.value.split("@")[0] != "actions/checkout":
                continue
            if ctx.skipped(("GHA-005",), uv.start_mark.line + 1, job=name):
                continue
            wk, wv = _get(step, "with")
            if isinstance(wv, MappingNode):
                pk, pv = _get(wv, "persist-credentials")
                if pk is not None:
                    if str(pv.value).lower() != "false":
                        notes.append(Note("GHA-005", name, None, "persist-credentials is set to keep the token on purpose; check whether a later step needs it"))
                    continue
            if pushes:
                notes.append(Note("GHA-005", name, None, f"a later step in this job uses git with the token ({pushes.group(0)}); "
                                  "keep it, or pass the token only to that step"))
                continue
            if wk is not None:
                if not _block(wv) or not wv.value:
                    notes.append(Note("GHA-005", name, None, "`with:` is in flow style or empty; add persist-credentials: false by hand"))
                    continue
                col = wv.value[0][0].start_mark.column
                ed.after[wk.start_mark.line].append(f"{' ' * col}persist-credentials: false")
            else:
                col = uk.start_mark.column
                ed.after[uv.end_mark.line] += [f"{' ' * col}with:", f"{' ' * (col + ctx.unit)}persist-credentials: false"]
    return ed.apply(), notes, []


def _fix_unsecure_commands(text: str, ctx: _Ctx):
    root = yaml.compose(text)
    ed, notes = _Edits(text), []
    holders = [(None, root)] + [(name, job) for name, _, job in _jobs(root)]
    holders += [(name, step) for name, _, job in _jobs(root) for step in _steps(job)]
    for name, node in holders:
        ek, ev = _get(node, "env")
        if not isinstance(ev, MappingNode):
            continue
        for k, v in _items(ev):
            if k.value == "ACTIONS_ALLOW_UNSECURE_COMMANDS" and isinstance(v, ScalarNode) and wa._truthy(v.value):
                if ctx.skipped(("GHA-012",), k.start_mark.line + 1, job=name):
                    continue
                if not _block(ev):
                    notes.append(Note("GHA-012", name, None, "`env:` is in flow style; remove the variable by hand"))
                    continue
                for n in range(k.start_mark.line, _last_line(v) + 1):
                    ed.delete.add(n)
                if len(ev.value) == 1 and ek.start_mark.line != k.start_mark.line:
                    ed.delete.add(ek.start_mark.line)  # the env: block would be empty
    return ed.apply(), notes, []


_EXPR_IN_LINE = re.compile(r"\$\{\{\s*(.*?)\s*\}\}")
_RESERVED_ENV = {"PATH", "HOME", "PWD", "SHELL", "USER", "CI", "TERM", "LANG", "HOSTNAME", "TMPDIR", "OLDPWD"}


def _env_name(expr: str, used: set[str]) -> str:
    e = expr.strip()
    if re.fullmatch(r"[A-Za-z_][\w-]*(?:\.[\w-]+|\[\d+\]|\['[^']+'\])*", e):
        parts = re.findall(r"[A-Za-z0-9_-]+", e)
        if parts[0] == "github":
            parts = parts[1:]
            if parts and parts[0] == "event":
                parts = parts[1:]
        parts = [p for p in parts if p != "outputs"] or ["value"]
        base = "_".join(parts)
    else:
        base = "value"
    base = re.sub(r"\W", "_", base.replace("-", "_")).upper().strip("_") or "VALUE"
    while len(base) > 40 and "_" in base:  # keep the most specific (last) parts
        base = base.split("_", 1)[1]
    if base[0].isdigit() or base.startswith(("GITHUB_", "RUNNER_", "ACTIONS_")) or base in _RESERVED_ENV:
        base = f"VAL_{base}"
    name, n = base, 2
    while name in used:
        name, n = f"{base}_{n}", n + 1
    return name


def _yaml_value(expr_text: str) -> str:
    return expr_text if not re.search(r": |\s#|^[\[{&*!|>'\"%@`]", expr_text) else "'" + expr_text.replace("'", "''") + "'"


def _shell_of(step, job, root) -> str | None:
    for node in (step,):
        _, sv = _get(node, "shell")
        if isinstance(sv, ScalarNode):
            return sv.value.strip().split()[0].lower()
    for node in (job, root):
        _, d = _get(node, "defaults")
        _, r = _get(d, "run")
        _, sv = _get(r, "shell")
        if isinstance(sv, ScalarNode):
            return sv.value.strip().split()[0].lower()
    return None


class _Frame:
    """One shell quoting context: the top level, a $( … ) or a ` … ` command substitution."""

    def __init__(self, kind: str):
        self.kind = kind          # "top" | "cmd" | "bt"
        self.quote: str | None = None
        self.paren = 0
        self.open_idx: int | None = None    # output index of the quote that opened '…'
        self.reopen_idx: int | None = None  # output index of the last '"${X}"' splice


_HEREDOC = re.compile(r"<<(-?)[ \t]*(['\"]?)([A-Za-z_][\w-]*)\2")


def _rewrite_posix(lines: list[str], first_col: int, names: dict[str, str]) -> list[str] | None:
    """Replace ${{ expr }} with ${NAME} in a POSIX shell script so it expands exactly where the
    expression was substituted before: '…' is closed around the variable ('"${NAME}"'), and
    $( … ), backticks, comments and unquoted heredocs are tracked. None when unsure."""
    stack = [_Frame("top")]
    heredoc: tuple[str, bool] | None = None
    out = []

    def var(m) -> str | None:
        name = names.get(m.group(1))
        return None if name is None else "${" + name + "}"

    for n, line in enumerate(lines):
        if heredoc is not None:  # unquoted heredoc body: variables expand, quotes are plain text
            delim, dash = heredoc
            if (line.lstrip("\t") if dash else line) == delim:
                heredoc = None
                out.append(line)
                continue
            bad = False

            def sub(m):
                nonlocal bad
                v = var(m)
                bad = bad or v is None
                return v or m.group(0)
            out.append(_EXPR_IN_LINE.sub(sub, line))
            if bad:
                return None
            continue
        col = first_col if n == 0 else 0
        res: list[str] = [line[:col]]
        pending: list[tuple[str, bool]] = []
        i = col
        while i < len(line):
            f = stack[-1]
            m = _EXPR_IN_LINE.match(line, i)
            if m:
                v = var(m)
                if v is None:
                    return None
                if f.quote == "'":
                    if f.open_idx == len(res) - 1:   # '${{ x }}… -> "${X}"'…
                        res.pop()
                        res.append(f'"{v}"' + "'")
                    else:
                        res.append(f"'\"{v}\"'")
                    f.reopen_idx, f.open_idx = len(res) - 1, None
                else:
                    res.append(v)
                i = m.end()
                continue
            c = line[i]
            if f.quote == "'":
                if c == "'":
                    if f.reopen_idx == len(res) - 1:  # …${{ x }}' -> …'"${X}"
                        res[-1] = res[-1][:-1]
                    else:
                        res.append(c)
                    f.quote = f.open_idx = f.reopen_idx = None
                else:
                    res.append(c)
                i += 1
                continue
            if c == "\\":
                res.append(line[i:i + 2])
                i += 2
                continue
            if f.quote == '"':
                if c == '"':
                    f.quote = None
                elif line.startswith("$(", i) and not line.startswith("$((", i):
                    stack.append(_Frame("cmd"))
                    res.append("$(")
                    i += 2
                    continue
                elif c == "`":
                    stack.append(_Frame("bt"))
                res.append(c)
                i += 1
                continue
            # unquoted
            if c == "'":
                f.quote, f.open_idx = "'", len(res)
                res.append(c)
            elif c == '"':
                f.quote = '"'
                res.append(c)
            elif c == "#" and (i == col or line[i - 1] in " \t;(|&"):
                rest = line[i:]
                if _EXPR_IN_LINE.search(rest):
                    rest = _EXPR_IN_LINE.sub(lambda mm: var(mm) or mm.group(0), rest)
                res.append(rest)
                break
            elif line.startswith("$(", i) and not line.startswith("$((", i):
                stack.append(_Frame("cmd"))
                res.append("$(")
                i += 2
                continue
            elif c == "`":
                if f.kind == "bt":
                    stack.pop()
                else:
                    stack.append(_Frame("bt"))
                res.append(c)
            elif c == "(" and f.kind == "cmd":
                f.paren += 1
                res.append(c)
            elif c == ")" and f.kind == "cmd":
                if f.paren == 0:
                    stack.pop()
                else:
                    f.paren -= 1
                res.append(c)
            elif line.startswith("<<", i) and not line.startswith("<<<", i):
                h = _HEREDOC.match(line, i)
                if h is None:
                    return None
                if h.group(2):   # quoted delimiter: nothing expands inside
                    return None
                pending.append((h.group(3), bool(h.group(1))))
                res.append(h.group(0))
                i = h.end()
                continue
            else:
                res.append(c)
            i += 1
        if len(pending) > 1:
            return None
        if pending:
            heredoc = pending[0]
        out.append("".join(res))
    if heredoc is not None or len(stack) != 1 or stack[0].quote is not None:
        return None  # unbalanced: the script was not read the way the shell reads it
    return out


def _rewrite_pwsh(lines: list[str], first_col: int, names: dict[str, str]) -> list[str] | None:
    out, single = [], False
    for n, line in enumerate(lines):
        col = first_col if n == 0 else 0
        res, i = [line[:col]], col
        while i < len(line):
            m = _EXPR_IN_LINE.match(line, i)
            if m:
                name = names.get(m.group(1))
                if name is None or single:  # nothing expands inside '…' in PowerShell
                    return None
                res.append("${env:" + name + "}")
                i = m.end()
                continue
            if line[i] == "'":
                single = not single
            res.append(line[i])
            i += 1
        out.append("".join(res))
    return out


def _fix_injection(text: str, ctx: _Ctx):
    root = yaml.compose(text)
    ed, notes = _Edits(text), []
    used = {k.value for k, _ in _items(_get(root, "env")[1])}
    for name, _, job in _jobs(root):
        used_job = used | {k.value for k, _ in _items(_get(job, "env")[1])}
        _, ro = _get(job, "runs-on")
        runs_on = " ".join(ed.lines[ro.start_mark.line:_last_line(ro) + 1]).lower() if ro is not None else ""
        for step in _steps(job):
            rk, rv = _get(step, "run")
            if not isinstance(rv, ScalarNode) or "${{" not in rv.value:
                continue
            step_name = _get(step, "name")[1]
            step_label = step_name.value if isinstance(step_name, ScalarNode) else None
            if ctx.skipped(("GHA-004",), *range(rk.start_mark.line + 1, _last_line(rv) + 2),
                           **({"job": name, "needle": f"`{step_label}`"} if step_label else {})):
                continue
            label = name
            if rv.style in ("'", '"'):
                notes.append(Note("GHA-004", label, None, "the script is a quoted YAML string; move the expressions to env: by hand"))
                continue
            if re.search(r"<<-?\s*['\"\\]", rv.value):
                notes.append(Note("GHA-004", label, None, "the script uses a quoted heredoc, where variables do not expand; edit it by hand"))
                continue
            shell = _shell_of(step, job, root) or ("pwsh" if "windows" in runs_on else "bash")
            posix = shell in ("bash", "sh", "zsh", "dash", "ksh")
            if not posix and shell not in ("pwsh", "powershell"):
                notes.append(Note("GHA-004", label, None, f"the step's shell is `{shell}`; move the expressions to env: by hand"))
                continue
            block = rv.style in ("|", ">")
            start = rk.start_mark.line + 1 if block else rv.start_mark.line
            end = _last_line(rv)
            seg = ed.lines[start:end + 1]
            if any(line.count("${{") != len(_EXPR_IN_LINE.findall(line)) for line in seg):
                notes.append(Note("GHA-004", label, None, "an expression spans several lines; move it to env: by hand"))
                continue
            ek, ev = _get(step, "env")
            if ek is not None and not (_block(ev) and ev.value):
                notes.append(Note("GHA-004", label, None, "the step's env: is in flow style or empty; move the expressions by hand"))
                continue
            existing = {v.value.strip(): k.value for k, v in _items(ev) if isinstance(v, ScalarNode)}
            step_used = used_job | {k.value for k, _ in _items(ev)}
            names: dict[str, str] = {}
            new_entries: list[tuple[str, str]] = []
            for line in seg:
                for m in _EXPR_IN_LINE.finditer(line):
                    expr = m.group(1)
                    if expr in names:
                        continue
                    direct = re.fullmatch(r"env\.([A-Za-z_]\w*)", expr)
                    if direct:
                        names[expr] = direct.group(1)
                        continue
                    whole = f"${{{{ {expr} }}}}"
                    if whole in existing:
                        names[expr] = existing[whole]
                        continue
                    nm = _env_name(expr, step_used)
                    step_used.add(nm)
                    names[expr] = nm
                    new_entries.append((nm, whole))
            first_col = 0 if block else rv.start_mark.column
            rewritten = (_rewrite_posix if posix else _rewrite_pwsh)(seg, first_col, names)
            if rewritten is None:
                notes.append(Note("GHA-004", label, None, "the script's quoting could not be read safely (or uses single quotes in PowerShell); move the expressions to env: by hand"))
                continue
            for off, new_line in enumerate(rewritten):
                ed.replace[start + off] = new_line
            if not new_entries:
                continue
            if ek is not None:
                col = ev.value[0][0].start_mark.column
                ed.after[ek.start_mark.line] += [f"{' ' * col}{n}: {_yaml_value(v)}" for n, v in new_entries]
            else:
                col = rk.start_mark.column
                ed.after[end] += [f"{' ' * col}env:"] + [f"{' ' * (col + ctx.unit)}{n}: {_yaml_value(v)}" for n, v in new_entries]
    return ed.apply(), notes, []


_WORKFLOW_FIXERS = [  # order matters: upgrades/pins first, then structural edits
    (("GHA-001", "GHA-015"), _fix_pins),
    (("GHA-002",), _fix_permissions),
    (("GHA-004",), _fix_injection),
    (("GHA-005",), _fix_checkout),
    (("GHA-006",), _fix_timeouts),
    (("GHA-012",), _fix_unsecure_commands),
]


def fix_workflow(text: str, resolver: RefResolver, timeout_minutes: int = DEFAULT_TIMEOUT_MINUTES,
                 workflows: dict[str, str] | None = None, skip: Counter | None = None):
    """Fix one workflow. Returns (new text, notes for findings left, notes for fixed findings).
    `workflows` ({path: text}) lets jobs that call a local reusable workflow get the permissions it needs.
    `skip` (Counter of (rule, job, message)) lists findings the user removed from the fix: they are left as they are."""
    try:
        root = yaml.compose(text)
    except yaml.YAMLError:
        return text, [], []
    ctx = _Ctx(resolver, timeout_minutes, _indent_unit(root), dict(workflows or {}))
    notes: list[Note] = []
    infos: list[Note] = []
    for rules, fixer in _WORKFLOW_FIXERS:
        before = wa.audit_workflow(text)
        # Where the removed findings are now (earlier fixes can move lines).
        ctx.skip_issues = [i for i in before if skip and skip[(i.rule_id, i.job, i.message)]]
        ctx.skip = {(i.rule_id, i.line) for i in ctx.skip_issues}
        if not any(i.rule_id in rules and (i.rule_id, i.line) not in ctx.skip for i in before):
            continue
        try:
            new, n, inf = fixer(text, ctx)
        except yaml.YAMLError:
            continue
        notes += n
        if new == text:
            continue
        after = wa.audit_workflow(new)
        added = _keys(after) - _keys(before)
        fewer = sum(i.rule_id in rules for i in after) < sum(i.rule_id in rules for i in before)
        if any(i.rule_id == wa.PARSE_ERROR for i in after) or added or not fewer:
            why = "it broke the YAML" if any(i.rule_id == wa.PARSE_ERROR for i in after) else (
                f"it added {', '.join(sorted({k[0] for k in added}))}" if added else "it did not remove the finding")
            notes += [Note(r, None, None, f"the automatic change was not kept: {why}") for r in rules]
            continue
        text = new
        infos += inf
    return text, notes, infos


# ---------------------------------------------------------------- repository files

_ACTIONS_ENTRY = ['- package-ecosystem: "github-actions"', '  directory: "/"', "  schedule:", '    interval: "weekly"']


def fix_dependabot(files: dict[str, str]) -> tuple[str, str] | str:
    """(path, new text) adding github-actions updates, or the reason it cannot be done."""
    path = next((p for p in wa.DEPENDABOT_FILES if p in files), None)
    if path is None:
        return wa.DEPENDABOT_FILES[0], "version: 2\nupdates:\n" + "\n".join("  " + e for e in _ACTIONS_ENTRY) + "\n"
    text = files[path]
    try:
        root = yaml.compose(text)
    except yaml.YAMLError:
        return f"{path} is not valid YAML"
    ed = _Edits(text)
    uk, uv = _get(root, "updates")
    if isinstance(uv, SequenceNode) and uv.value and not uv.flow_style:
        col = uv.value[0].start_mark.column - 2
        if col < 0 or ed.lines[uv.value[0].start_mark.line][col:col + 1] != "-":
            return f"could not read the layout of `updates:` in {path}; add the github-actions entry by hand"
        ed.after[_last_line(uv)] += [" " * col + e for e in _ACTIONS_ENTRY]
    elif uk is None and isinstance(root, MappingNode):
        body = ed.apply().rstrip("\r\n")
        return path, body + "\nupdates:\n" + "\n".join("  " + e for e in _ACTIONS_ENTRY) + "\n"
    else:
        return f"`updates:` in {path} is empty or in flow style; add the github-actions entry by hand"
    return path, ed.apply()


_OWNER = re.compile(r"@[A-Za-z0-9][\w-]*(?:/[\w.-]+)?|[^@\s]+@[^@\s]+\.[A-Za-z]{2,}")


def clean_codeowners(owners: str | None) -> str | None:
    """Space-separated owners (@user, @org/team or e-mail), or None if not valid."""
    parts = (owners or "").replace(",", " ").split()
    if not parts or not all(_OWNER.fullmatch(p) for p in parts):
        return None
    return " ".join(parts)


def fix_codeowners(files: dict[str, str], owners: str) -> tuple[str, str]:
    path = next((p for p in wa.CODEOWNERS_FILES if p in files), None)
    line = f"/.github/workflows/ {owners}"
    if path is None:
        return wa.CODEOWNERS_FILES[1], ("# Changes to GitHub Actions workflows need a review from these owners.\n" + line + "\n")
    text = files[path]
    return path, text.rstrip("\r\n") + ("\n" if text.strip() else "") + line + "\n"


# ---------------------------------------------------------------- whole repository

def _diff(path: str, old: str, new: str) -> str:
    return "".join(difflib.unified_diff(old.splitlines(keepends=True), new.splitlines(keepends=True),
                                        fromfile=f"a/{path}", tofile=f"b/{path}"))


def _reason(issue: Issue, notes: list[Note]) -> str | None:
    for n in notes:
        if n.rule == issue.rule_id and (n.job is None or n.job == issue.job) and (n.match is None or n.match in issue.message):
            return n.text
    return None


def fix_repository(files: dict[str, str], *, resolver: RefResolver | None = None,
                   timeout_minutes: int = DEFAULT_TIMEOUT_MINUTES, codeowners: str | None = None,
                   on_update=None, skip: set[tuple[str, int, str]] | None = None) -> FixState:
    """Fix every guardrail finding that can be fixed safely; {path: text} in, FixState out.

    `skip` ({(path, line, rule)}, as the audit reports them) are findings the user removed from the fix: they are
    left as they are and are not listed as issues (like waived findings)."""
    resolver = resolver or RefResolver()
    owners = clean_codeowners(codeowners)
    state = FixState()

    def update(message: str | None = None):
        if on_update:
            on_update(state, message)

    audit = wa.audit_repository(files)
    skip = skip or set()
    n = 0
    by_file: dict[str, list[Issue]] = defaultdict(list)
    skipped: dict[str, Counter] = defaultdict(Counter)
    for w in audit.workflows:
        for i in w["issues"]:
            if (w["path"], i["line"] or 1, i["rule_id"]) in skip:
                skipped[w["path"]][(i["rule_id"], i["job"], i["message"])] += 1
                continue
            n += 1
            issue = Issue(n, w["path"], i["line"] or 1, i["rule_id"], i["message"], i["severity"], job=i["job"])
            by_file[w["path"]].append(issue)
    for i in audit.repository:
        if (i["path"], 1, i["rule_id"]) in skip:
            continue
        n += 1
        by_file[i["path"]].append(Issue(n, i["path"], 1, i["rule_id"], i["message"], i["severity"]))
    for path, issues in by_file.items():
        state.issues += issues
        state.files.append(FileFix(path, files.get(path, "")))
    update(f"{len(state.issues)} finding(s) in {len(state.files)} file(s)")

    for ff in state.files:
        issues = by_file[ff.path]
        state.current, ff.status, ff.attempts = ff.path, "fixing", 1
        for i in issues:
            i.status = "fixing" if i.rule_id in AUTO_RULES else "pending"
        update(f"Fixing {ff.path}")
        notes: list[Note] = []
        infos: list[Note] = []
        new = ff.original
        if ff.path.startswith(wa.WORKFLOW_DIR + "/"):
            new, notes, infos = fix_workflow(ff.original, resolver, timeout_minutes, files, skipped[ff.path])
            left = _keys(wa.audit_workflow(new)) - skipped[ff.path]
            for i in issues:
                key = (i.rule_id, i.job, i.message)
                if left[key]:
                    left[key] -= 1
                    i.status, i.reason = "not_fixed", _reason(i, notes) or MANUAL.get(i.rule_id) or "could not be fixed automatically"
                else:
                    i.status, i.reason = "fixed", _reason(i, infos)
        else:  # repository-level files
            for i in issues:
                result: tuple[str, str] | str
                if i.rule_id == "GHA-017":
                    result = fix_dependabot({**files, ff.path: new} if new else files)
                elif i.rule_id == "GHA-018" and owners:
                    result = fix_codeowners({**files, ff.path: new} if new else files, owners)
                else:
                    result = MANUAL.get(i.rule_id, "could not be fixed automatically")
                if isinstance(result, str):
                    i.status, i.reason = "not_fixed", result
                else:
                    ff.path, new = result
                    i.file = ff.path
                    i.status = "fixed"
        if new != ff.original:
            ff.fixed, ff.diff = new, _diff(ff.path, ff.original, new)
            left_n = sum(i.status != "fixed" for i in issues)
            ff.status = "partial" if left_n else "fixed"
            ff.message = f"{left_n} finding(s) need a manual change" if left_n else None
        else:
            ff.status = "failed"
            ff.message = "needs manual changes"
        update(f"{ff.path}: {ff.status}")

    state.current, state.done = None, True
    fixed = sum(i.status == "fixed" for i in state.issues)
    state.message = READY_MESSAGE if fixed else NOTHING_FIXED_MESSAGE
    update(f"Done: {fixed} of {len(state.issues)} finding(s) fixed")
    return state


def recheck(files: dict[str, str], state: FixState) -> dict:
    """Audit the repository again with the fixed files applied (summary before and after)."""
    after = dict(files)
    for f in state.files:
        if f.fixed is not None:
            after[f.path] = f.fixed
    return {"before": wa.audit_repository(files).summary, "after": wa.audit_repository(after).summary}


def add_codeowners(result: dict, owners: str) -> dict | str:
    """Fix the CODEOWNERS finding (GHA-018) of a finished guardrails fix result in place, once the user
    names the code owner on the Fix page. Returns the updated result, or why it cannot be done."""
    owners_clean = clean_codeowners(owners)
    if owners_clean is None:
        return "code owners must be GitHub users or teams like @alice or @my-org/platform (or e-mail addresses)"
    if result.get("kind") != "guardrails":
        return "this is not a workflow fix"
    open_ = [i for i in result["issues"] if i["rule_id"] == "GHA-018" and i["status"] != "fixed"]
    if not open_:
        return "there is no CODEOWNERS finding left to fix"
    issue = open_[0]
    ff = next((f for f in result["files"] if f["path"] == issue["file"]), None)
    if ff is None:
        return "the CODEOWNERS file is not part of this fix"
    current = ff["fixed"] if ff["fixed"] is not None else ff["original"]
    path, new = fix_codeowners({ff["path"]: current} if current else {}, owners_clean)
    ff["path"], issue["file"] = path, path
    ff["fixed"], ff["diff"] = new, _diff(path, ff["original"], new)
    for i in open_:
        i["status"], i["reason"] = "fixed", None
    left = [i for i in result["issues"] if i["file"] == path and i["status"] != "fixed"]
    ff["status"] = "partial" if left else "fixed"
    ff["message"] = f"{len(left)} finding(s) need a manual change" if left else None
    summary = result["summary"]
    summary["fixed"] = sum(i["status"] == "fixed" for i in result["issues"])
    summary["not_fixed"] = sum(i["status"] == "not_fixed" for i in result["issues"])
    summary["files_changed"] = sum(1 for f in result["files"] if f["fixed"] is not None)
    after = (result.get("recheck") or {}).get("after")
    if after and after.get("by_rule", {}).get("GHA-018"):
        n = after["by_rule"].pop("GHA-018")  # a repository-level warning: no workflow changes pass/fail
        after["issues"] -= n
        after["warnings"] -= n
    result["message"] = READY_MESSAGE
    result["codeowners"] = owners_clean
    return result


def changed_paths(state: FixState) -> list[str]:
    return [f.path for f in state.files if f.fixed is not None]


__all__ = ["AUTO_RULES", "add_codeowners", "DEFAULT_TIMEOUT_MINUTES", "FixState", "RefResolver", "ResolveError", "clean_codeowners",
           "fix_repository", "fix_workflow", "parse_refs", "recheck"]

