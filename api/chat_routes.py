"""AI assistant on the website (client request, Dec 2026).

POST /api/chat           the agent in the chat: answer a message about the current scan, scan a
                         GitHub link, propose fixes, report a fix and its verification
                         (oracle/assistant.py; same facts as /api/agent)
POST /api/waivers/apply  return the waiver file with waivers added / removed, after
                         the user confirms an exclude / include proposal

Both take the scan session's files from the browser; nothing is stored on the
server. The waiver file is cloudcostguard-waivers.yml at the root of the
scanned files, the same file the CLI, pre-commit hook and CI read.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from cloudsmell_polyglot.config import WAIVERS_FILE, ConfigError, Waiver, dump_waivers, load_config, parse_waivers
from oracle.agent.redact import redact
from oracle.assistant import PROMPT_VERSION, AgentHooks, Review, answer
from oracle.llm import LLMError

from .bench_routes import ROOT

router = APIRouter(prefix="/api")

MAX_MESSAGES = 40
MAX_MESSAGE_CHARS = 4000


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=20_000)


class ChatFile(BaseModel):
    path: str
    content: str


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1)
    files: list[ChatFile] = []           # empty: no scan loaded yet (the chat can scan a GitHub link)
    ratings: dict[str, Literal["correct", "false_positive"]] = {}
    fix_job_id: str | None = Field(default=None, max_length=40)


class WaiverEntry(BaseModel):
    file: str = Field(min_length=1, max_length=500)
    rule: str = Field(min_length=1, max_length=20)
    line: int | None = None
    reason: str = Field(default="", max_length=500)


class ApplyWaiversRequest(BaseModel):
    files: list[ChatFile] = []
    add: list[WaiverEntry] = []
    remove: list[WaiverEntry] = []


def _scan(files: list[ChatFile]) -> dict:
    from .app import SourceFile, scan_sources  # late import: app.py includes this router
    return scan_sources([SourceFile(path=f.path, content=f.content) for f in files])


@router.post("/chat")
def chat(req: ChatRequest) -> dict:
    history = [{"role": m.role, "content": m.content} for m in req.messages][-MAX_MESSAGES:]
    if history[0]["role"] != "user":
        history = history[1:]
    if not history or history[-1]["role"] != "user":
        raise HTTPException(422, "the last message must be from the user")
    if len(history[-1]["content"]) > MAX_MESSAGE_CHARS:
        raise HTTPException(413, f"message too long (max {MAX_MESSAGE_CHARS} characters)")
    from .agent_routes import analysis_id_for, audit_log, report_for  # late: agent_routes imports fix_routes
    from .app import GitHubScanRequest, scan_github

    files = {f.path: f.content for f in req.files}
    scan = _scan(req.files) if req.files else {"findings": [], "waived": [], "waivers": []}
    log = audit_log()

    def fix_report() -> dict | None:
        try:
            return report_for(req.fix_job_id) if req.fix_job_id else None
        except HTTPException:
            return None

    hooks = AgentHooks(scan_repository=lambda url: scan_github(GitHubScanRequest(url=url)),
                       fix_report=fix_report, fix_job_id=req.fix_job_id, audit_entries=log.entries,
                       analysis=analysis_id_for(files, scan["waivers"]) if files else None)
    review = Review(files=files, findings=scan["findings"], waived=scan["waived"], waivers=scan["waivers"],
                    ratings=dict(req.ratings), hooks=hooks)
    cfg = load_config(ROOT).llm
    try:
        reply = answer(cfg, review, history)
    except LLMError as e:
        raise HTTPException(409 if "not set" in str(e) or "credentials" in str(e) else 502, str(e)) from None
    loaded = next((a for a in reply.actions if a["type"] == "scan_loaded"), None)
    analysis = (analysis_id_for(review.files, review.waivers) if loaded else hooks.analysis)
    log.record("chat", analysis=analysis, model=cfg.model, provider=cfg.provider, prompt_version=PROMPT_VERSION,
               question=redact(history[-1]["content"]).text[:500], answer=reply.text[:2000],
               tools=[a["type"] for a in reply.actions], fix_job=req.fix_job_id)
    return {"reply": reply.text, "actions": reply.actions, "usage": reply.usage, "accuracy": review.accuracy(),
            "analysis": analysis}


def _same(w: Waiver, e: WaiverEntry) -> bool:
    return (w.file, w.rule, w.line) == (e.file, e.rule, e.line)


@router.post("/waivers/apply")
def apply_waivers(req: ApplyWaiversRequest) -> dict:
    """The waiver file after adding and removing entries (the browser saves it in the scan session)."""
    current = next((f.content for f in req.files if f.path == WAIVERS_FILE), None)
    try:
        waivers = parse_waivers(current, WAIVERS_FILE) if current else []
    except ConfigError as e:
        raise HTTPException(422, str(e)) from None
    waivers = [w for w in waivers if not any(_same(w, e) for e in req.remove)]
    for e in req.add:
        if not e.reason.strip():
            raise HTTPException(422, f"waiver for {e.file} ({e.rule}) needs a reason")
        if not any(_same(w, e) for w in waivers):
            waivers.append(Waiver(file=e.file, rule=e.rule, line=e.line, reason=" ".join(e.reason.split())))
    return {"path": WAIVERS_FILE, "content": dump_waivers(waivers), "count": len(waivers)}
