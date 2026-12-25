"""Phase 2 (client spec): "Fix All Errors & Warnings" for scanned code.

POST /api/fix starts a background job that fixes every finding in the given
files (oracle/autofix.py). The job's result is updated as it runs, so
GET /api/jobs/{id} shows live progress per issue. Nothing is committed or
pushed here: the fixed files are kept in the job for review, download, and
(Phase 3) commit / pull request after the user approves.
"""

from __future__ import annotations

import io
import json
import os
from tempfile import NamedTemporaryFile
import re
import zipfile
from pathlib import Path, PurePosixPath

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from cloudsmell_polyglot.config import CONFIG_FILE, MINIMAL_CONFIG, WAIVERS_FILE, ConfigError, Waiver, parse_waivers
from cloudsmell_polyglot.plugins import PLUGINS
from oracle.autofix import PROMPT_VERSION, fix_all
from oracle.llm import sum_usage, usage_of

from . import bench_routes
from .bench_routes import _llm_status, _make_llm
from .jobs import Job, jobs

router = APIRouter(prefix="/api")

MAX_FIX_FILES = 200
MAX_FIX_BYTES = 10_000_000
SKIP_REASON = "removed from this fix on the website"


class FixFile(BaseModel):
    path: str = Field(min_length=1, max_length=500)
    content: str


class SkipFinding(BaseModel):
    file: str = Field(min_length=1, max_length=500)
    line: int
    rule_id: str = Field(min_length=1, max_length=20)


class FixAllRequest(BaseModel):
    files: list[FixFile] = Field(min_length=1)
    label: str | None = Field(default=None, max_length=300)
    surface: str = Field(default="web", pattern="^(web|chat)$")  # where the user approved the fix
    repository: dict | None = None  # from a GitHub scan; kept for Phase 3 (commit / pull request)
    # True when the user added or removed waivers on the website: the waiver file
    # (and a minimal config if the project has none) is then part of the pull request.
    waivers_edited: bool = False
    # Findings the user removed from this fix on the website (✕ on a finding). They are left as
    # they are, like waived findings, but only for this fix: nothing is written to the waiver file.
    skip: list[SkipFinding] = Field(default_factory=list, max_length=2000)


def _results_dir() -> Path:
    return bench_routes.DATA_DIR / "fix-results"


def save_result(job_id: str, result: dict) -> None:
    """Keep a finished fix result on disk so a server restart does not lose it."""
    d = _results_dir()
    d.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", dir=d, encoding="utf-8", delete=False) as tmp:
        json.dump(result, tmp)
    os.replace(tmp.name, d / f"{job_id}.json")


def load_result(job_id: str, *, include_failed: bool = False) -> dict | None:
    """A finished fix result: from the running job, else from disk."""
    job = jobs.get(job_id)
    if job is not None and job.kind == "autofix" and job.status == "done" and job.result:
        return job.result
    if not re.fullmatch(r"[0-9a-f]{6,40}", job_id):
        return None
    p = _results_dir() / f"{job_id}.json"
    result = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None
    return result if include_failed or (result and not result.get("job_error")) else None


def _clean_path(path: str) -> str:
    parts = [p for p in PurePosixPath(path.replace("\\", "/")).parts if p not in ("", ".", "..", "/")]
    return "/".join(parts)


@router.post("/fix", status_code=202)
def start_fix_all(req: FixAllRequest) -> dict:
    files: dict[str, str] = {}
    waivers_text, has_config = None, False
    for f in req.files:
        path = _clean_path(f.path)
        if path == WAIVERS_FILE:
            waivers_text = f.content
        elif path == CONFIG_FILE:
            has_config = True
        elif path and PurePosixPath(path).suffix in PLUGINS:
            files[path] = f.content
    try:
        waivers = parse_waivers(waivers_text, WAIVERS_FILE) if waivers_text else []
    except ConfigError as e:
        raise HTTPException(422, str(e)) from None
    # Project files to commit with the fixes (Phase 3) when the user changed the waivers.
    extra_files: dict[str, str] = {}
    if req.waivers_edited and waivers_text is not None:
        extra_files[WAIVERS_FILE] = waivers_text
        if not has_config:
            extra_files[CONFIG_FILE] = MINIMAL_CONFIG
    skipped = [Waiver(_clean_path(f.file), f.rule_id, SKIP_REASON, f.line, "website") for f in req.skip]
    if not files:
        raise HTTPException(422, "no Python, TypeScript, Java or C# files to fix")
    if len(files) > MAX_FIX_FILES:
        raise HTTPException(413, f"too many files (max {MAX_FIX_FILES})")
    if sum(len(c.encode()) for c in files.values()) > MAX_FIX_BYTES:
        raise HTTPException(413, f"files too large (max {MAX_FIX_BYTES // 1_000_000} MB in total)")

    llm = _make_llm(None)  # 409 with a clear message if no API key is configured
    status = _llm_status()
    from .agent_routes import analysis_id_for, audit_log
    analysis = analysis_id_for(files, [{"file": w.file, "rule": w.rule, "line": w.line, "reason": w.reason}
                                       for w in waivers])

    def work(job: Job):
        def on_update(state, message):
            job.result = {**state.to_dict(), "model": status["model"], "label": req.label, "repository": req.repository,
                          "usage": sum_usage(usage_of(llm)), "extra_files": extra_files, "waived": len(waivers) > 0,
                          "skipped": [{"file": w.file, "line": w.line, "rule_id": w.rule} for w in skipped],
                          "prompt_version": PROMPT_VERSION, "provider": status["provider"], "analysis": analysis}
            if message:
                job.info(message)

        job.info(f"Using {status['model']} via {status['provider']}; every fix is re-scanned before it counts")
        if waivers:
            job.info(f"{len(waivers)} waiver(s) from {WAIVERS_FILE}: waived findings are left as they are")
        if skipped:
            job.info(f"{len(skipped)} finding(s) removed from this fix by you: left as they are")
        state = fix_all(files, llm, max_attempts=status["max_attempts"], on_update=on_update, waivers=waivers + skipped)
        on_update(state, None)
        # The agent's view of the result: Finding → Rationale → Proposed diff → Verification, and the audit trail.
        from oracle.agent import core
        report = core.fix_report(job.result)
        job.result["agent_report"] = report
        core.record_fix(audit_log(), job.id, job.result, report, provider=status["provider"], analysis=analysis)
        s = report["summary"]
        job.info(f"Verification: {s['passed']} file(s) passed, {s['failed']} failed, {s['not_verified']} re-scan only "
                 "(tests are never run on the server)")
        u = job.result["usage"]
        if u["calls"]:
            job.info(f"Tokens used: {u['total_tokens']:,} ({u['input_tokens']:,} in, {u['output_tokens']:,} out) "
                     f"in {u['calls']} LLM call(s)")
        save_result(job.id, job.result)
        return job.result

    job = jobs.submit("autofix", f"Fix all · {req.label or f'{len(files)} file(s)'}",
                      {"files": len(files), "model": status["model"], "label": req.label}, work)
    # Pressing Fix All (or Confirm in the chat) is the user's approval to generate fixes; record it with the job.
    audit_log().record("approval", analysis=analysis, action="start_fix", surface=req.surface, fix_job=job.id,
                       files=len(files), model=status["model"], provider=status["provider"],
                       prompt_version=PROMPT_VERSION, skipped=len(skipped))
    return job.to_dict()


@router.get("/fix/{job_id}/download")
def download_fixed(job_id: str) -> StreamingResponse:
    """The fixed files (changed files only) as a zip, keeping their paths."""
    job = jobs.get(job_id)
    if job is not None and job.kind == "autofix" and job.status != "done":
        raise HTTPException(409, "the fix job has not finished")
    result = load_result(job_id)
    if result is None:
        raise HTTPException(404, "unknown fix job")
    changed = [f for f in result["files"] if f["fixed"] is not None]
    if not changed:
        raise HTTPException(404, "no files were changed")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in changed:
            z.writestr(f["path"], f["fixed"])
        for path, content in (result.get("extra_files") or {}).items():  # edited waivers (and config)
            z.writestr(path, content)
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/zip",
                             headers={"Content-Disposition": f'attachment; filename="cloudcostguard-fixes-{job_id}.zip"'})
