"""Audit trail: an append-only record of every recommendation, fix and approval.

One JSON object per line in <data dir>/audit.jsonl. Each record has:

  id, at (UTC timestamp), event, analysis (scan id), file, line, rule_id,
  model, provider, prompt_version, analyzer_version, knowledge_version, detail

Events:
  recommendation   a finding and the recommendation given for it (no LLM involved)
  fix_proposed     the LLM's proposed change for a finding: status, diff and
                   whether secrets were replaced before the code was sent
  verification     what was checked for a proposed file change and the outcome
  approval         the user approved an action (start a fix, commit and pull request)
  chat             the chatbot answered: model, prompt version, tools it used and
                   the findings it referred to (the conversation text is not stored)

Records never contain secrets: code goes to the LLM only after redaction, and
the audit keeps diffs, which are made from the user's own files.
"""

from __future__ import annotations

import hashlib
import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

_LOCK = threading.Lock()
MAX_DIFF_CHARS = 20_000


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


class AuditLog:
    def __init__(self, path: Path):
        self.path = Path(path)

    def record(self, event: str, *, analysis: str | None = None, file: str | None = None, line: int | None = None,
               rule_id: str | None = None, model: str | None = None, provider: str | None = None,
               prompt_version: str | None = None, **detail) -> dict:
        from cloudsmell_polyglot import __version__ as analyzer_version
        from .knowledge import knowledge_version
        entry = {"id": uuid.uuid4().hex[:12], "at": now(), "event": event, "analysis": analysis, "file": file,
                 "line": line, "rule_id": rule_id, "model": model, "provider": provider, "prompt_version": prompt_version,
                 "analyzer_version": analyzer_version, "knowledge_version": knowledge_version(), "detail": detail}
        if isinstance(detail.get("diff"), str) and len(detail["diff"]) > MAX_DIFF_CHARS:
            detail["diff"] = detail["diff"][:MAX_DIFF_CHARS] + "\n… (truncated; full diff in the fix result)"
        with _LOCK:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry

    def entries(self, *, analysis: str | None = None, file: str | None = None, rule_id: str | None = None,
                event: str | None = None, fix_job: str | None = None, limit: int = 500) -> list[dict]:
        """Newest first."""
        if not self.path.is_file():
            return []
        out = []
        with _LOCK:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        for raw in reversed(lines):
            try:
                e = json.loads(raw)
            except ValueError:
                continue
            if analysis and e.get("analysis") != analysis:
                continue
            if file and e.get("file") != file:
                continue
            if rule_id and e.get("rule_id") != rule_id:
                continue
            if event and e.get("event") != event:
                continue
            if fix_job and (e.get("detail") or {}).get("fix_job") != fix_job:
                continue
            out.append(e)
            if len(out) >= limit:
                break
        return out

    def seen(self, analysis: str, event: str = "recommendation") -> bool:
        """Whether recommendations for this analysis were recorded already (an identical re-scan adds nothing)."""
        if not self.path.is_file():
            return False
        needle = f'"event": "{event}", "analysis": "{analysis}"'
        with _LOCK:
            return needle in self.path.read_text(encoding="utf-8")
