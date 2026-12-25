"""The agent on the website (client spec "AI Agent", Dec 2026).

POST /api/agent/analyze          scan files and explain every finding (no LLM): Finding →
                                 Rationale → What to fix → Production impact → Reliability
GET  /api/agent/overview         scope, what is sent to the LLM, reliability figures and methods
GET  /api/agent/fix/{id}/report  a finished fix as Finding → Rationale → Proposed diff → Verification
GET  /api/agent/audit            the audit trail (filter by analysis, file, rule, event, fix job)
POST /api/agent/approve          record an explicit approval (the chatbot's Confirm, Commit & PR)

The chatbot (/api/chat) uses the same functions, so both give the same answers.
"""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from cloudsmell_polyglot.config import WAIVERS_FILE
from cloudsmell_polyglot.plugins import PLUGINS
from oracle.agent import core
from oracle.agent.audit import AuditLog

from . import bench_routes
from .fix_routes import load_result

router = APIRouter(prefix="/api/agent")


def audit_log() -> AuditLog:
    return AuditLog(bench_routes.DATA_DIR / "audit.jsonl")


def source_files(files: dict[str, str]) -> dict[str, str]:
    return {p: c for p, c in files.items() if PurePosixPath(p).suffix in PLUGINS}


def analysis_for(files: dict[str, str], scan: dict | None = None) -> tuple[dict, dict]:
    """(scan result, analysis) for browser files {path: content}; the id depends on source files and waivers."""
    from .app import SourceFile, scan_sources  # late import: app.py includes this router
    scan = scan or scan_sources([SourceFile(path=p, content=c) for p, c in files.items()])
    analysis = core.analyze(source_files(files), scan, audit=audit_log())
    return scan, analysis


def analysis_id_for(files: dict[str, str], waivers: list[dict]) -> str:
    return core.analysis_id(source_files(files), repr(waivers))


class AgentFile(BaseModel):
    path: str = Field(min_length=1, max_length=500)
    content: str


class AnalyzeRequest(BaseModel):
    files: list[AgentFile] = Field(min_length=1)


@router.post("/analyze")
def analyze(req: AnalyzeRequest) -> dict:
    scan, analysis = analysis_for({f.path: f.content for f in req.files})
    return {"scan_summary": scan["summary"], **analysis}


class GuardAnalyzeRequest(BaseModel):
    files: dict[str, str] = Field(min_length=1)


@router.post("/guardrails/analyze")
def guardrails_analyze(req: GuardAnalyzeRequest) -> dict:
    """Every GitHub Actions guardrail finding explained (Finding → SOT → What to Fix → Results)."""
    from cloudsmell_polyglot import workflow_audit as wa
    from oracle.agent import guard
    files = {p: c for p, c in req.files.items() if wa.is_guardrail_file(p)}
    return guard.analyze(files)


@router.get("/overview")
def overview() -> dict:
    return core.overview()


def _fresh_accuracy(report: dict) -> dict:
    """Accuracy figures come from recorded benchmark data, not from the fix itself: recompute them when a saved
    report is served, so a fix made before the data was measured shows today's figures (this run's result is
    computed by the page from the saved verification, which is kept)."""
    from oracle.agent.accuracy import for_code, for_guardrail
    items = []
    for i in report.get("items", []):
        try:
            if i.get("kind") == "guardrail":
                acc = for_guardrail(i["rule_id"], auto=(i.get("remediation") or {}).get("auto", True))
            else:
                acc = for_code(i["rule_id"], i.get("file"))
        except Exception:  # noqa: BLE001 - keep the saved figures if the data cannot be read
            acc = i.get("accuracy")
        items.append({**i, "accuracy": acc})
    return {**report, "items": items}


def report_for(job_id: str) -> dict:
    result = load_result(job_id)
    if result is None:
        raise HTTPException(404, "unknown or unfinished fix job")
    saved = result.get("agent_report")
    # Reports saved before the Finding → SOT → What to Fix → Results flow lack accuracy: rebuild them.
    if saved and all("accuracy" in i for i in saved.get("items", [])):
        return _fresh_accuracy(saved)
    if not result.get("done"):
        raise HTTPException(409, "the fix job has not finished")
    if result.get("kind") == "guardrails":
        from oracle.agent import guard
        return guard.fix_report(result)
    return core.fix_report(result)


@router.get("/fix/{job_id}/report")
def fix_report(job_id: str) -> dict:
    return report_for(job_id)


@router.get("/audit")
def audit(analysis: str | None = None, file: str | None = None, rule_id: str | None = None,
          event: str | None = None, fix_job: str | None = None, limit: int = 300) -> dict:
    entries = audit_log().entries(analysis=analysis, file=file, rule_id=rule_id, event=event, fix_job=fix_job,
                                  limit=max(1, min(limit, 2000)))
    return {"entries": entries, "count": len(entries), "path": "data/audit.jsonl"}


class ApproveRequest(BaseModel):
    action: Literal["start_fix", "commit_pr", "apply_waivers"]
    analysis: str | None = Field(default=None, max_length=40)
    fix_job: str | None = Field(default=None, max_length=40)
    findings: list[str] = Field(default_factory=list, max_length=500)
    surface: Literal["web", "chat"] = "web"
    note: str | None = Field(default=None, max_length=500)


@router.post("/approve")
def approve(req: ApproveRequest) -> dict:
    """Record that the user explicitly approved an action (it does not perform the action)."""
    entry = audit_log().record("approval", analysis=req.analysis, action=req.action, fix_job=req.fix_job,
                               findings=req.findings[:100], surface=req.surface, note=req.note)
    return {"recorded": entry["id"], "at": entry["at"]}


__all__ = ["analysis_for", "analysis_id_for", "audit_log", "report_for", "router", "WAIVERS_FILE"]
