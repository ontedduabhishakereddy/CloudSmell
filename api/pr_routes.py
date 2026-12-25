"""Phase 3 (client spec): commit, push and pull request for the fixes of a fix job.

POST /api/pr/prepare   check token, access, fork and target branch; suggest texts (writes nothing)
POST /api/pr/publish   after explicit approval: commit, push and open the PR as a background job
GET  /api/pr/config    whether the server has a GITHUB_TOKEN to fall back on

The token comes with each request (or from GITHUB_TOKEN in the server's
environment). It is used for the GitHub calls only: never stored in the job,
logged or returned.
"""

from __future__ import annotations

import hashlib
import json
import os

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from cloudsmell_polyglot.github import TOKEN_ENV
from oracle.pull_request import GitHubAPI, PublishRequest, prepare, publish

from .fix_routes import load_result
from .jobs import Job, JobFailed, jobs

router = APIRouter(prefix="/api/pr")


class PrepareRequest(BaseModel):
    fix_job_id: str = Field(min_length=1, max_length=40)
    additional_fix_id: str | None = Field(default=None, min_length=1, max_length=40)
    scan_id: str | None = None
    token: str | None = Field(default=None, max_length=500)
    fork_url: str | None = Field(default=None, max_length=500)


class PublishBody(PrepareRequest):
    approved: bool = False
    selection_digest: str | None = None
    base_branch: str | None = Field(default=None, max_length=200)
    branch: str = Field(min_length=1, max_length=200)
    commit_message: str = Field(min_length=1, max_length=20_000)
    pr_title: str = Field(min_length=1, max_length=300)
    pr_body: str = Field(default="", max_length=60_000)
    create_pr: bool = True


def _token(given: str | None) -> str:
    token = (given or "").strip() or os.environ.get(TOKEN_ENV, "").strip()
    if not token:
        raise HTTPException(400, f"a GitHub token is required (enter one, or set {TOKEN_ENV} in the server's .env)")
    return token


def _fix_result(job_id: str) -> dict:
    job = jobs.get(job_id)
    if job is not None and job.kind == "autofix" and job.status != "done":
        raise HTTPException(409, "the fix job has not finished")
    result = load_result(job_id)
    if result is None or not result.get("done"):
        raise HTTPException(404, "unknown fix job; run Fix All again")
    return result


def _selection(req: PrepareRequest) -> dict:
    first = _fix_result(req.fix_job_id)
    if not req.additional_fix_id:
        return first
    from .history_routes import get_entry
    if not req.scan_id:
        raise HTTPException(422, "Select both fixes from a saved scan.")
    ids = {f["job_id"] for f in get_entry(req.scan_id)["fixes"]}
    if not {req.fix_job_id, req.additional_fix_id} <= ids:
        raise HTTPException(409, "Selected fixes belong to different scans.")
    second = _fix_result(req.additional_fix_id)
    code, workflow = sorted((first, second), key=lambda r: r.get("kind") == "guardrails")
    if code.get("kind") == "guardrails" or workflow.get("kind") != "guardrails":
        raise HTTPException(409, "Select one completed fix of each type.")
    repo = code.get("repository") or {}
    if not repo.get("commit") or repo != workflow.get("repository"):
        raise HTTPException(409, "Selected fixes must share a repository and commit.")
    paths = set()
    for result in (code, workflow):
        changed = [f["path"] for f in result["files"] if f.get("fixed") is not None]
        changed.extend(result.get("extra_files") or {})
        if not changed or paths.intersection(changed) or len(changed) != len(set(changed)):
            raise HTTPException(409, "Each selected fix must have distinct changed files.")
        paths.update(changed)
    return {**code, "kind": "both", "files": code["files"] + workflow["files"],
            "issues": code["issues"] + workflow["issues"],
            "extra_files": {**code.get("extra_files", {}), **workflow.get("extra_files", {})}}


def _changed_files(result: dict) -> dict:
    files = {f["path"]: f["fixed"] for f in result["files"] if f.get("fixed") is not None}
    return {**files, **(result.get("extra_files") or {})}


def _digest(files: dict) -> str:
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


@router.get("/config")
def pr_config() -> dict:
    return {"server_token": bool(os.environ.get(TOKEN_ENV, "").strip())}


@router.post("/prepare")
def pr_prepare(req: PrepareRequest) -> dict:
    result = _selection(req)
    plan = prepare(GitHubAPI(_token(req.token)), result, (req.fork_url or "").strip() or None)
    return {**plan.to_dict(), "selection_digest": _digest(_changed_files(result))}


@router.post("/publish", status_code=202)
def pr_publish(req: PublishBody) -> dict:
    if not req.approved:
        raise HTTPException(400, "explicit approval is required before anything is committed or pushed")
    result = _selection(req)
    api = GitHubAPI(_token(req.token))
    fork_url = (req.fork_url or "").strip() or None
    # Re-check on the server: the push target always comes from the verified plan, not the browser.
    plan = prepare(api, result, fork_url)
    if not plan.ready:
        raise HTTPException(409, " ".join(plan.errors) or "not ready to publish")
    files = _changed_files(result)
    if req.selection_digest and req.selection_digest != _digest(files):
        raise HTTPException(409, "These fixes changed. Check access and review the updated files again.")
    pub = PublishRequest(
        head_repo=plan.head_repo, base_repo=plan.base_repo,
        base_branch=(req.base_branch or "").strip() or plan.base_branch, commit=plan.commit,
        branch=req.branch.strip(), commit_message=req.commit_message, pr_title=req.pr_title.strip(),
        pr_body=req.pr_body, create_pr=req.create_pr,
    )

    def work(job: Job):
        def on_update(state, message):
            job.result = {**state.to_dict(), "head_repo": pub.head_repo, "base_repo": pub.base_repo,
                          "base_branch": pub.base_branch, "branch": pub.branch, "files": sorted(files),
                          "pr_title": pub.pr_title, "pr_body": pub.pr_body}
            if message:
                job.info(message)

        state = publish(api, pub, files, on_update)
        on_update(state, None)
        from .agent_routes import audit_log
        audit_log().record("approval", analysis=result.get("analysis"), action="commit_pr", fix_job=req.fix_job_id,
                           surface="web", head_repo=pub.head_repo, base_repo=pub.base_repo, branch=pub.branch,
                           files=sorted(files), pr_url=job.result.get("pr_url"), error=state.error)
        if state.error:
            raise JobFailed(state.error)
        return job.result

    job = jobs.submit("publish", f"Commit & PR · {pub.head_repo}:{pub.branch}",
                      {"head_repo": pub.head_repo, "base_repo": pub.base_repo, "base_branch": pub.base_branch,
                       "branch": pub.branch, "files": len(files), "fix_job_id": req.fix_job_id, "additional_fix_id": req.additional_fix_id}, work)
    return job.to_dict()
