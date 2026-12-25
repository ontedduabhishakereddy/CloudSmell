"""Phase 3 guardrails API: config, waivers, pre-commit hook, MCP, CI, workflow security and its fixes."""

from __future__ import annotations

import json
import os
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from cloudsmell_polyglot import github
from cloudsmell_polyglot import workflow_audit as wa
from cloudsmell_polyglot import workflow_fix as wf
from cloudsmell_polyglot.config import ConfigError, load_config

from .fix_routes import SkipFinding, _clean_path, load_result, save_result
from .jobs import Job, jobs

ROOT = Path(__file__).resolve().parents[1]
router = APIRouter(prefix="/api")

# Mirrors mcp-server/cloudsmell_mcp/server.py (checked by tests/test_api_phase23.py).
MCP_TOOLS = [
    {"name": "cloudsmell_scan", "input": "paths: files/directories (absolute, or relative to the workspace)",
     "output": '{"findings": [...], "waived": N, "blocking": true/false}'},
    {"name": "cloudsmell_explain", "input": "rule_id, e.g. CS-001",
     "output": "name, severity, plain-English description, fix hint, impact, risks"},
    {"name": "cloudsmell_analyze", "input": "folder (default: workspace), optional finding_id",
     "output": "each finding explained: evidence, why, what to fix, production impact, reliability"},
    {"name": "cloudsmell_verify_fix", "input": "changes: {path: new content}",
     "output": "per file: passed / failed / not_verified with syntax, re-scan, tests and API call checks; "
               "never writes"},
    {"name": "cloudsmell_overview", "input": "none",
     "output": "scope, what is sent to an LLM, approval rules, reliability figures and methods"},
]


def _workflow_security() -> dict:
    """Audit this repository's GitHub Actions setup and the CI template against every guardrail rule."""
    files = wa.read_local(ROOT.parent)
    result = wa.audit_repository(files).to_dict()
    for p in sorted((ROOT / "ci" / "github").glob("*.yml")):  # the template users copy must pass too
        issues = [i.to_dict() for i in wa.audit_workflow(p.read_text(encoding="utf-8"))]
        result["workflows"].append({"path": p.relative_to(ROOT).as_posix(), "ok": not issues, "issues": issues})
    return {
        "rules": [r.to_dict() for r in wa.RULES.values()],
        "files": result["workflows"],
        "repository": result["repository"],
        "summary": result["summary"],
        "dependabot": any(p in files for p in wa.DEPENDABOT_FILES),
    }


class GuardrailsRepoRequest(BaseModel):
    url: str = Field(min_length=1, max_length=500)
    ref: str | None = Field(None, max_length=200)


@router.post("/guardrails/github")
def guardrails_github(req: GuardrailsRepoRequest) -> dict:
    """Download only a repository's workflow and settings files and audit them against every guardrail rule."""
    repo = github.parse_url(req.url.strip(), req.ref or None)
    if repo is None:
        raise HTTPException(422, "not a GitHub repository URL (expected https://github.com/owner/repo)")
    repo = github.RepoRef(repo.owner, repo.repo, repo.ref)  # guardrail files live at the root, ignore /tree/<ref>/<folder>
    try:
        fetched = github.fetch(repo, keep=wa.is_guardrail_file)
    except github.GitHubError as e:
        raise HTTPException(502 if "cannot reach" in str(e) else 400, str(e)) from None
    files = dict(fetched.files)
    result = wa.audit_repository(files).to_dict()
    info = github.repo_info(repo)
    return {
        "target": {"owner": repo.owner, "repo": repo.repo, "ref": repo.ref, "commit": fetched.commit,
                   "url": f"https://github.com/{repo.owner}/{repo.repo}", "folder": None, "truncated": False,
                   # Fork status matters for the pull request with the fixes (same as a code scan).
                   "fork": info.fork if info else None, "parent": info.parent if info else None,
                   "default_branch": info.default_branch if info else None},
        "files": files,  # workflows plus dependabot.yml / CODEOWNERS: the fixer edits these too
        **result,
    }


class GuardFixRequest(BaseModel):
    files: dict[str, str] = Field(min_length=1)
    repository: dict | None = None  # from a GitHub scan or repository check; needed for Commit & PR
    label: str | None = Field(default=None, max_length=300)
    timeout_minutes: int = Field(default=wf.DEFAULT_TIMEOUT_MINUTES, ge=1, le=360)
    codeowners: str | None = Field(default=None, max_length=300)
    # Findings the user removed from this fix (✕ on a finding), as the audit reports them; left as they are.
    skip: list[SkipFinding] = Field(default_factory=list, max_length=2000)


MAX_GUARD_FILES = 300
RULE_BASED = "rule-based edits (no AI)"
MAX_GUARD_BYTES = 5_000_000


@router.post("/guardrails/fix", status_code=202)
def guardrails_fix(req: GuardFixRequest) -> dict:
    """Fix the guardrail findings of a repository's workflow files (exact edits, no LLM) as a background
    job with the same result shape as Fix All, so the Fix page and Commit & PR work the same way."""
    files = {c: t for p, t in req.files.items() if (c := _clean_path(p)) and wa.is_guardrail_file(c)}
    if not any(p.startswith(wa.WORKFLOW_DIR + "/") for p in files):
        raise HTTPException(422, "no GitHub Actions workflow files (.github/workflows/*.yml) to fix")
    if len(files) > MAX_GUARD_FILES or sum(len(t.encode()) for t in files.values()) > MAX_GUARD_BYTES:
        raise HTTPException(413, "too many or too large workflow files")
    owners = (req.codeowners or "").strip() or None
    if owners and wf.clean_codeowners(owners) is None:
        raise HTTPException(422, "code owners must be GitHub users or teams like @alice or @my-org/platform (or e-mail addresses)")
    label = req.label or (f"{req.repository['owner']}/{req.repository['repo']}" if req.repository and req.repository.get("owner")
                          else f"{len(files)} file(s)")

    skip = {(_clean_path(f.file), f.line, f.rule_id) for f in req.skip}
    from oracle.agent import core
    from .agent_routes import audit_log
    analysis = core.analysis_id(files, "guardrails" + repr(sorted(skip)))

    def work(job: Job):
        def on_update(state, message):
            job.result = {**state.to_dict(), "model": None, "label": label, "repository": req.repository, "usage": None,
                          "extra_files": {}, "waived": False, "timeout_minutes": req.timeout_minutes, "analysis": analysis,
                          "skipped": [{"file": f, "line": n, "rule_id": r} for f, n, r in sorted(skip)]}
            if message:
                job.info(message)

        job.info("Fixing workflow files with exact edits (no AI); each change must pass a re-check of all "
                 f"{len(wa.RULES)} rules before it is kept")
        if skip:
            job.info(f"{len(skip)} finding(s) removed from this fix by you: left as they are")
        state = wf.fix_repository(files, timeout_minutes=req.timeout_minutes, codeowners=owners, on_update=on_update,
                                  skip=skip)
        on_update(state, None)
        check = wf.recheck(files, state)
        job.result["recheck"] = check
        job.result["kind"] = "guardrails"
        from oracle.agent import guard
        job.result["agent_report"] = guard.fix_report({**job.result, "done": True})
        # Same audit trail as AI fixes: each proposed edit and each file's verification.
        core.record_fix(audit_log(), job.id, job.result, job.result["agent_report"], provider=RULE_BASED,
                        analysis=analysis)
        job.info(f"Re-check of the whole repository: {check['before']['issues']} finding(s) before, "
                 f"{check['after']['issues']} after ({check['after']['errors']} error(s))")
        save_result(job.id, job.result)
        return job.result

    job = jobs.submit("autofix", f"Fix workflows · {label}",
                      {"files": len(files), "label": label, "kind": "guardrails"}, work)
    # Pressing Fix workflows is the user's approval to generate these edits; record it with the job.
    audit_log().record("approval", analysis=analysis, action="start_fix", surface="web", fix_job=job.id,
                       files=len(files), provider=RULE_BASED, skipped=len(skip))
    return job.to_dict()


class CodeownersRequest(BaseModel):
    codeowners: str = Field(min_length=1, max_length=300)


def _github_get(path: str, token: str | None) -> dict | None:
    from oracle.pull_request import GitHubAPI, GitHubAPIError
    API = github.API
    try:
        if token:
            return GitHubAPI(token).request("GET", path)[0]
        import urllib.request
        req = urllib.request.Request(API + path, headers={"Accept": "application/vnd.github+json", "User-Agent": "cloudsmell"})
        with urllib.request.urlopen(req, timeout=10, context=github._ssl_context()) as resp:  # noqa: S310 (fixed host)
            return json.load(resp)
    except (GitHubAPIError, OSError, ValueError):
        return None


@router.get("/guardrails/fix/{job_id}/codeowners-suggestion")
def guardrails_codeowners_suggestion(job_id: str) -> dict:
    """A code owner to pre-fill on the Fix page: the repository owner when it is a person, else the GitHub
    account of the server's token (the person who will raise the pull request). The user can change it."""
    result = load_result(job_id)
    if result is None:
        raise HTTPException(404, "fix result not found")
    token = os.environ.get(github.TOKEN_ENV, "").strip() or None
    owner = (result.get("repository") or {}).get("owner")
    if owner:
        info = _github_get(f"/users/{owner}", token)
        if info and info.get("type") == "User" and info.get("login"):
            return {"owner": "@" + info["login"], "source": "the repository owner"}
    if token:
        me = _github_get("/user", token)
        if me and me.get("login"):
            return {"owner": "@" + me["login"], "source": "your GitHub account (the token in .env)"}
    return {"owner": None, "source": None}


@router.post("/guardrails/fix/{job_id}/codeowners")
def guardrails_fix_codeowners(job_id: str, req: CodeownersRequest) -> dict:
    """Add the CODEOWNERS entry (GHA-018) to a finished workflow fix once the user names the code owner on the
    Fix page, without running the whole fix again."""
    result = load_result(job_id)
    if result is None:
        raise HTTPException(404, "fix result not found (it may still be running)")
    updated = wf.add_codeowners(result, req.codeowners)
    if isinstance(updated, str):
        raise HTTPException(422, updated)
    from oracle.agent import guard
    updated["agent_report"] = guard.fix_report({**updated, "done": True})
    job = jobs.get(job_id)
    if job is not None:
        job.result = updated
        job.info(f"Added {updated['codeowners']} as code owner of .github/workflows/")
    save_result(job_id, updated)
    return updated


def _read(rel: str) -> str | None:
    p = ROOT / rel
    return p.read_text(encoding="utf-8") if p.is_file() else None


@router.get("/guardrails")
def guardrails() -> dict:
    try:
        cfg = load_config(ROOT)
        config = {
            "path": str(cfg.path.relative_to(ROOT)) if cfg.path else None,
            "enabled_rules": sorted(cfg.enabled_rules) if cfg.enabled_rules is not None else None,
            "emulator": cfg.emulator,
            "endpoint": cfg.endpoint,
            "llm": {"provider": cfg.llm.provider, "model": cfg.llm.model, "api_key_env": cfg.llm.api_key_env,
                    "base_url": cfg.llm.base_url, "max_attempts": cfg.llm.max_attempts},
            "waivers": [{"file": w.file, "rule": w.rule, "line": w.line, "reason": w.reason, "source": w.source}
                        for w in cfg.waivers],
        }
        config_error = None
    except ConfigError as e:
        config, config_error = None, str(e)

    bin_dir = ROOT / ".venv" / "bin"
    mcp_cmd = str(bin_dir / "cloudsmell-mcp")
    return {
        "config": config,
        "config_error": config_error,
        "config_yaml": _read(".cloudcostguard.yml"),
        "waivers_yaml": _read("cloudcostguard-waivers.yml"),
        "precommit": {
            "script": _read("hooks/pre-commit"),
            "install": [
                f"cp {ROOT / 'hooks' / 'pre-commit'} .git/hooks/pre-commit",
                "chmod +x .git/hooks/pre-commit",
            ],
            "demo": f"{ROOT / 'hooks' / 'demo.sh'}",
        },
        "mcp": {
            "tools": MCP_TOOLS,
            "command": mcp_cmd,
            "cursor_json": json.dumps({"mcpServers": {"cloudsmell": {
                "command": mcp_cmd, "env": {"CLOUDSMELL_WORKSPACE": "${workspaceFolder}"}}}}, indent=2),
            "claude_code": f'claude mcp add cloudsmell --env CLOUDSMELL_WORKSPACE="$PWD" -- {mcp_cmd}',
        },
        "ci": {"path": "ci/github/cloudsmell.yml", "target": ".github/workflows/cloudsmell.yml",
               "yaml": _read("ci/github/cloudsmell.yml")},
        "workflow_security": _workflow_security(),
    }
