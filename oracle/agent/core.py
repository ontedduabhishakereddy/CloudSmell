"""The CloudCostGuard agent: scan → explain → (optional, approved) fix → verify.

One implementation behind every surface (website, chatbot, CLI, MCP), so they
give the same answer for the same code:

  analyze(files, scan)       static findings (no AI) turned into explained
                             recommendations: Finding → Rationale → What to fix →
                             Production impact → Reliability
  fix_report(result, ...)    a finished fix as Finding → Rationale → Proposed
                             diff → Verification, per finding
  record_*                   the audit trail for each step

Detection is always the static rules. The LLM only writes the patch (Fix All)
and answers questions in the chat from these same facts.
"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict

from cloudsmell_polyglot import __version__ as ANALYZER_VERSION

from . import knowledge, reliability, verify
from .audit import AuditLog, now
from .redact import LLM_DATA_POLICY

FLOW = ["Finding", "SOT", "What to Fix", "Results"]


def analysis_id(files: dict[str, str], extra: str = "") -> str:
    """Stable id of a scan: the same files (and waivers) give the same id on every surface."""
    h = hashlib.sha256()
    for path in sorted(files):
        h.update(path.encode() + b"\0" + files[path].encode() + b"\0")
    h.update(extra.encode() + ANALYZER_VERSION.encode() + knowledge.knowledge_version().encode())
    return "a-" + h.hexdigest()[:12]


def finding_id_map(findings: list[dict]) -> dict[str, dict]:
    """F1, F2, ... in the scan's order (the chatbot and the website use the same ids)."""
    return {f"F{n}": f for n, f in enumerate(findings, 1)}


def analyze(files: dict[str, str], scan: dict, *, audit: AuditLog | None = None, surface: str = "web") -> dict:
    """Explain every finding of a scan result (scan_sources / CLI scan shape)."""
    aid = analysis_id(files, repr(scan.get("waivers")))
    cards = [knowledge.card(f, files.get(f["file"]), fid=fid) for fid, f in finding_id_map(scan["findings"]).items()]
    by_rule = defaultdict(int)
    for c in cards:
        by_rule[c["rule_id"]] += 1
    in_tests = sum(1 for c in cards if c["finding"]["evidence"]["test_code"])
    result = {
        "id": aid,
        "created_at": now(),
        "analyzer_version": ANALYZER_VERSION,
        "knowledge_version": knowledge.knowledge_version(),
        "flow": FLOW,
        "summary": {
            "findings": len(cards), "by_rule": dict(by_rule), "in_test_code": in_tests,
            "waived": len(scan.get("waived") or []), "files_scanned": (scan.get("summary") or {}).get("files_scanned"),
            "skipped": len(scan.get("skipped") or []),
        },
        "cards": cards,
        "waived": scan.get("waived") or [],
        "detection_source": "Static rules (smells/catalog.yaml) found these findings; no AI was used to detect them.",
    }
    if audit is not None and not audit.seen(aid):
        for c in cards:
            audit.record("recommendation", analysis=aid, file=c["file"], line=c["line"], rule_id=c["rule_id"],
                         surface=surface, finding_id=c["id"], message=c["message"], action=c["remediation"]["action"],
                         detection_precision=_best_precision(c))
    return result


def _best_precision(card: dict) -> dict | None:
    det = card["reliability"]["detection"]
    if not det.get("available"):
        return None
    m = det[det["best"]]
    return {"percent": m["percent"], "numerator": m["numerator"], "denominator": m["denominator"], "scope": m["scope"]}


def overview() -> dict:
    """Scope, data policy and reliability figures: the same page on the website and in the chat."""
    return {"scope": knowledge.scope(), "llm_data": LLM_DATA_POLICY, "reliability": reliability.summary(),
            "flow": FLOW, "approval": APPROVAL}


APPROVAL = [
    "The agent only proposes changes. Starting a fix (which calls the LLM) needs your confirmation.",
    "Fixed files are kept for review; nothing is written to your repository by the website.",
    "Committing and opening a pull request needs a second, explicit approval on the Commit & PR page; the agent "
    "never merges, never pushes to the default branch and never deploys.",
    "The CLI writes a patch file and changes your files only with --apply after you answer yes.",
]


# ---------------------------------------------------------------- fixes

_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", re.MULTILINE)


def hunks_for_line(diff: str, line: int, slack: int = 3) -> str:
    """The diff hunks that touch the original line (± slack); the whole diff if none does."""
    parts = re.split(r"(?m)^(?=@@ )", diff)
    head, hunks = parts[0], parts[1:]
    hit = []
    for h in hunks:
        m = _HUNK.match(h)
        if not m:
            continue
        start, count = int(m.group(1)), int(m.group(2) or 1)
        if start - slack <= line <= start + count + slack:
            hit.append(h)
    return head + "".join(hit) if hit else diff


def file_verification(file: dict, issues: list[dict], local: list[dict] | None, remote: bool) -> dict:
    checks = verify.static_checks(issues, file["status"], file.get("message"))
    if file.get("fixed") is not None:
        if local is not None:
            checks += local
        else:
            checks.append(verify.check("tests", "not_run", verify.NOT_RUN_REMOTE if remote else verify.NOT_RUN_UNCONFIGURED))
            checks.append(verify.check("api_calls", "not_measured", "API calls were not counted (no tests ran)."))
    return {"checks": checks, **verify.overall(checks)}


def fix_report(result: dict, *, local_checks: dict[str, list[dict]] | None = None, remote: bool = True) -> dict:
    """Finding → Rationale → Proposed diff → Verification for every issue of a finished Fix All result."""
    files = {f["path"]: f for f in result.get("files", [])}
    by_file = defaultdict(list)
    for i in result.get("issues", []):
        by_file[i["file"]].append(i)
    verification = {p: file_verification(files[p], by_file[p], (local_checks or {}).get(p), remote) for p in files}
    items = []
    for i in result.get("issues", []):
        f = files.get(i["file"], {})
        c = knowledge.card({k: i[k] for k in ("rule_id", "file", "line", "message", "severity")}, f.get("original"))
        expl = [e for e in f.get("explanations") or [] if e["rule_id"] == i["rule_id"]]
        near = [e for e in expl if e.get("line") is None or abs(e["line"] - i["line"]) <= 3] or expl
        diff = hunks_for_line(f["diff"], i["line"]) if f.get("fixed") is not None and i["status"] == "fixed" else ""
        items.append({
            "issue": i["id"], "file": i["file"], "line": i["line"], "rule_id": i["rule_id"], "status": i["status"],
            "kind": "code", "rule_name": c["rule_name"], "message": c["message"],
            "finding": c["finding"], "rationale": c["rationale"], "remediation": c["remediation"],
            "production_impact": c["production_impact"], "reliability": c["reliability"], "accuracy": c["accuracy"],
            "diff": diff,
            "explanation": {
                "ai": [e["text"] for e in near],
                "source": "written by the LLM with the patch; check it against the diff" if near else None,
                "expected_change": c["remediation"]["action"],
            } if i["status"] == "fixed" else None,
            "not_fixed_reason": i.get("reason") if i["status"] != "fixed" else None,
            "verification": verification.get(i["file"]),
        })
    statuses = [v["status"] for p, v in verification.items() if files[p].get("fixed") is not None]
    return {"flow": FLOW, "items": items, "files": verification,
            "summary": {s: statuses.count(s) for s in ("passed", "failed", "not_verified")},
            "model": result.get("model"), "prompt_version": result.get("prompt_version")}


def record_fix(audit: AuditLog, job_id: str, result: dict, report: dict, *, provider: str | None = None,
               analysis: str | None = None) -> None:
    files = {f["path"]: f for f in result.get("files", [])}
    for it in report["items"]:
        f = files.get(it["file"], {})
        audit.record("fix_proposed", analysis=analysis, file=it["file"], line=it["line"], rule_id=it["rule_id"],
                     model=result.get("model"), provider=provider, prompt_version=result.get("prompt_version"),
                     fix_job=job_id, status=it["status"], reason=it["not_fixed_reason"], diff=it["diff"] or None,
                     ai_explanation=(it["explanation"] or {}).get("ai"), secrets_redacted=f.get("redacted") or [])
    for path, v in report["files"].items():
        if files[path].get("fixed") is None:
            continue
        audit.record("verification", analysis=analysis, file=path, model=result.get("model"), provider=provider,
                     prompt_version=result.get("prompt_version"), fix_job=job_id, status=v["status"],
                     summary=v["summary"], checks=[{k: c[k] for k in ("name", "status", "summary")} for c in v["checks"]])
