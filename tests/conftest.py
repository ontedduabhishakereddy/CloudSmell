import textwrap

import pytest

from cloudsmell_polyglot.catalog import load_catalog
from cloudsmell_polyglot.plugins.python import analyze


@pytest.fixture
def findings():
    """findings(code) -> list of (rule_id, line) for a Python snippet."""

    def run(code: str, rule_id: str | None = None):
        result = analyze(textwrap.dedent(code), "snippet.py", load_catalog())
        return [(f.rule_id, f.line) for f in result if rule_id is None or f.rule_id == rule_id]

    return run


@pytest.fixture(autouse=True)
def _isolated_audit_log(tmp_path, monkeypatch):
    """Tests never write to the real audit trail (.ccg-data/audit.jsonl)."""
    from api import agent_routes
    from oracle.agent.audit import AuditLog
    log = AuditLog(tmp_path / "audit.jsonl")
    monkeypatch.setattr(agent_routes, "audit_log", lambda: log)
    return log
