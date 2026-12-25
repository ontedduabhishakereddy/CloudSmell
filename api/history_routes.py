"""History: every scan, its fixes and its pull request, so the user can revisit them.

POST   /api/history         save a scan session {label, files, result}; returns {id}
GET    /api/history         list (newest first) with summaries
GET    /api/history/{id}    the full scan session (files and result) to load it again
PATCH  /api/history/{id}    attach a fix job {fix: {job_id, kind}} or a pull request {pr: {...}}
DELETE /api/history/{id}    remove an entry

Stored as JSON files in the server's data folder (.ccg-data/history/). Fix results
themselves are already saved by the fix routes (.ccg-data/fix-results/).
"""

from __future__ import annotations

import json
import re
import os
import threading
from tempfile import NamedTemporaryFile
import uuid
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from . import bench_routes
from .fix_routes import FixAllRequest, start_fix_all
from .guard_routes import GuardFixRequest, guardrails_fix
from .jobs import jobs

router = APIRouter(prefix="/api/history")
_LOCK = threading.RLock()
MAX_BYTES = 30_000_000


def _dir():
    d = bench_routes.DATA_DIR / "history"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _path(entry_id: str):
    if not re.fullmatch(r"[0-9a-f]{12}", entry_id):
        raise HTTPException(404, "unknown history entry")
    return _dir() / f"{entry_id}.json"


def _load(entry_id: str) -> dict:
    p = _path(entry_id)
    if not p.is_file():
        raise HTTPException(404, "unknown history entry")
    return json.loads(p.read_text(encoding="utf-8"))


def _save(entry: dict) -> None:
    with _LOCK:
        path = _path(entry["id"])
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
            json.dump(entry, tmp, ensure_ascii=False)
        os.replace(tmp.name, path)


class HistoryFile(BaseModel):
    path: str
    content: str


class SaveRequest(BaseModel):
    label: str = Field(min_length=1, max_length=300)
    files: list[HistoryFile] = []
    result: dict


@router.post("")
def save(req: SaveRequest) -> dict:
    entry = {"id": uuid.uuid4().hex[:12], "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "label": req.label, "files": [f.model_dump() for f in req.files], "result": req.result,
             "fixes": [], "pr": None}
    if len(json.dumps(entry)) > MAX_BYTES:
        raise HTTPException(413, "scan too large to keep in history")
    _save(entry)
    return {"id": entry["id"], "at": entry["at"]}


def _fix_summary(fix: dict) -> dict:
    from .fix_routes import load_result
    job = jobs.get(fix["job_id"])
    result = load_result(fix["job_id"], include_failed=True)
    out = {**fix, "done": bool(result and result.get("done"))}
    out["status"] = "done" if out["done"] else job.status if job else "interrupted"
    if job and job.error:
        out["error"] = job.error
    if result and result.get("job_error"):
        out.update(status="failed", error=result["job_error"])
    if result:
        out["summary"] = result.get("summary")
        rep = result.get("agent_report") or {}
        out["verification"] = rep.get("summary")
    return out


@router.get("")
def list_history() -> dict:
    entries = []
    for p in _dir().glob("*.json"):
        try:
            e = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        r = e.get("result") or {}
        g = (r.get("guardrails") or {}).get("summary") or {}
        entries.append({
            "id": e["id"], "at": e["at"], "label": e["label"],
            "repository": (r.get("repository") or {}).get("url"),
            "summary": r.get("summary"), "guardrails": {"issues": g.get("issues"), "errors": g.get("errors")} if g else None,
            "operations": e.get("operations", {}),
            "fixes": [_fix_summary(f) for f in e.get("fixes") or []],
            "pr": e.get("pr"),
        })
    entries.sort(key=lambda e: e["at"], reverse=True)
    return {"entries": entries}


@router.get("/{entry_id}")
def get_entry(entry_id: str) -> dict:
    return _load(entry_id)


class FixRef(BaseModel):
    job_id: str = Field(min_length=6, max_length=40)
    kind: Literal["code", "guardrails"] = "code"


class PrRef(BaseModel):
    additional_fix_id: str | None = Field(default=None, max_length=40)
    url: str | None = Field(default=None, max_length=500)
    title: str | None = Field(default=None, max_length=300)
    branch: str | None = Field(default=None, max_length=300)
    fix_job_id: str | None = Field(default=None, max_length=40)


class PatchRequest(BaseModel):
    fix: FixRef | None = None
    pr: PrRef | None = None


@router.patch("/{entry_id}")
def patch(entry_id: str, req: PatchRequest) -> dict:
    with _LOCK:
        entry = _load(entry_id)
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        if req.fix:
            entry["fixes"] = [f for f in entry.get("fixes") or [] if f["job_id"] != req.fix.job_id]
            entry["fixes"].append({**req.fix.model_dump(), "at": now})
        if req.pr:
            entry["pr"] = {**req.pr.model_dump(), "at": now}
        _save(entry)
    return {"id": entry_id, "fixes": entry["fixes"], "pr": entry["pr"]}


@router.delete("/{entry_id}")
def delete(entry_id: str) -> dict:
    p = _path(entry_id)
    if p.is_file():
        p.unlink()
    return {"deleted": entry_id}

class StartOperation(BaseModel):
    selection: Literal["code", "guardrails", "both"]
    code: FixAllRequest | None = None
    guardrails: GuardFixRequest | None = None


@router.put("/{entry_id}/operations/{operation_id}")
def start_operation(entry_id: str, operation_id: uuid.UUID, req: StartOperation) -> dict:
    selected = ["code", "guardrails"] if req.selection == "both" else [req.selection]
    if any((getattr(req, kind) is not None) != (kind in selected) for kind in ("code", "guardrails")):
        raise HTTPException(422, "Supply the inputs for each selected fix.")
    with _LOCK:
        entry = _load(entry_id)
        operations = entry.setdefault("operations", {})
        key = str(operation_id)
        operation = operations.setdefault(key, {"selection": req.selection, "jobs": {}, "errors": {}})
        if operation["selection"] != req.selection:
            raise HTTPException(409, "This operation already has a different selection.")
        if any(getattr(req, kind).repository != entry["result"].get("repository") for kind in selected):
            raise HTTPException(409, "Fix inputs must belong to this scan.")
        for kind in selected:
            if kind in operation["jobs"]:
                continue
            body = getattr(req, kind)
            try:
                job = start_fix_all(body) if kind == "code" else guardrails_fix(body)
            except HTTPException as exc:
                operation["errors"][kind] = str(exc.detail)
            else:
                operation["jobs"][kind] = job["id"]
                operation["errors"].pop(kind, None)
                entry["fixes"].append({"job_id": job["id"], "kind": kind, "selection": req.selection,
                                       "operation": key, "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
            _save(entry)
        return operation
