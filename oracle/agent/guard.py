"""The AI Agent for GitHub Actions guardrail findings (same flow as cloud cost findings):
Finding -> SOT -> What to Fix -> Results.

Detection is the static workflow check (cloudsmell_polyglot/workflow_audit.py); fixes
are exact rule-based edits (workflow_fix.py), no LLM. Production effects come from
smells/guardrails_impact.yaml; accuracy from reports/guardrails (accuracy.for_guardrail).
"""

from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
from pathlib import Path

import yaml

from cloudsmell_polyglot import workflow_audit as wa
from cloudsmell_polyglot import workflow_fix as wf

from . import verify
from .accuracy import for_guardrail
from .knowledge import first_sentence, snippet

ROOT = Path(__file__).resolve().parents[2]
_IMPACT = ROOT / "smells" / "guardrails_impact.yaml"
if not _IMPACT.is_file():  # installed wheel
    _IMPACT = Path(__file__).resolve().parents[2] / "cloudsmell_polyglot" / "guardrails_impact.yaml"

DISCLAIMER = ("The workflows were not run here. Let CI run on the pull request and watch the first runs after "
              "merging before relying on these effects.")


@lru_cache(maxsize=1)
def _impact() -> dict:
    return yaml.safe_load(_IMPACT.read_text(encoding="utf-8")) if _IMPACT.is_file() else {}


def card(issue: dict, source: str | None = None, *, fid: str | None = None) -> dict:
    """Explain one workflow finding ({rule_id, file, line, message, severity, job})."""
    rid, path, line = issue["rule_id"], issue["file"], issue.get("line") or 1
    rule = wa.RULES.get(rid)
    title = rule.title if rule else "Workflow could not be read"
    auto = rid in wf.AUTO_FIX
    imp = _impact().get(rid, {})
    docs = list(rule.docs) if rule else []
    where = f"{path}" + (f", job {issue['job']}" if issue.get("job") else "") + f", line {line}"
    full = wf.AUTO_FIX[rid] if auto else (wf.MANUAL.get(rid) or (rule.fix if rule else "Correct the file by hand."))
    action = first_sentence(full) or full
    rest = full[len(action):].strip()
    return {
        "id": fid,
        "kind": "guardrail",
        "rule_id": rid,
        "rule_name": title,
        "severity": issue.get("severity") or (rule.severity if rule else "error"),
        "file": path,
        "line": line,
        "message": issue["message"],
        "language": "GitHub Actions",
        "finding": {
            "summary": f"{rid} {title}: {issue['message']} ({where}).",
            "shows": f"{title}: {issue['message']} ({where}).",
            "basis": f"Static rule {rid} read the workflow file and found that it does not meet the setting GitHub's "
                     "security documentation recommends. Detected by reading the YAML, not by AI.",
            "evidence": {"snippet": snippet(source, line, 2), "test_code": False, "loop_line": None,
                         "call": None, "context": None,
                         "detection": None, "limitations": None,
                         "source": "static rule (no AI): the workflow check matched this condition"},
        },
        "rationale": {
            "why": rule.why if rule else "The file is not valid YAML, so GitHub cannot run it.",
            "short_why": first_sentence(rule.why) if rule else "The file is not valid YAML.",
            "impact": {},
            "impact_short": {},
            "service": None,
            "test_code_note": None,
            "source": f"Rule {rid} ({title}), based on GitHub's security documentation"
                      + (" and the OpenSSF Scorecard checks" if any("scorecard" in d for d in docs) else "") + ".",
            "source_links": docs,
        },
        "remediation": {
            "action": action,
            "steps": [x for x in (rest, rule.fix if rule else None) if x],
            "batch": None,
            "auto": auto,
            "by": "exact rule-based edit (no AI)" if auto else "manual change (needs your decision)",
            "basis": f"The fix follows the recommendation in {('GitHub documentation' if docs else 'the rule')} for {rid}; "
                     + ("the edit is kept only if the file is still valid YAML, the finding is gone and no new finding "
                        "appears." if auto else "it changes behaviour, so it is not done automatically."),
            "when_to_waive": None,
        },
        "production_impact": {
            "expected": [imp["expected"]] if imp.get("expected") else [],
            "risks": list(imp.get("risks") or []),
            "checks": ["Let CI run on the pull request", "Watch the first workflow runs after merging"],
            "disclaimer": DISCLAIMER,
        },
        "reliability": {"detection": {"available": False, "reason": "not hand-labelled yet"}, "fix": {"available": False}},
        "accuracy": for_guardrail(rid, auto=auto),
    }


def analyze(files: dict[str, str]) -> dict:
    """Cards for every guardrail finding of a repository's workflow files."""
    audit = wa.audit_repository(files).to_dict()
    cards = []
    for wfile in audit["workflows"]:
        for issue in wfile["issues"]:
            cards.append(card({**issue, "file": wfile["path"]}, files.get(wfile["path"])))
    for issue in audit.get("repository") or []:
        path = issue.get("path") or ".github"
        cards.append(card({**issue, "file": path}, files.get(path)))
    for n, c in enumerate(cards, 1):
        c["id"] = f"G{n}"
    return {"cards": cards, "summary": audit.get("summary")}


def fix_report(result: dict) -> dict:
    """A finished workflow fix as Finding → SOT → What to Fix → Results (same shape as core.fix_report)."""
    from .core import hunks_for_line
    files = {f["path"]: f for f in result.get("files", [])}
    by_file = defaultdict(list)
    for i in result.get("issues", []):
        by_file[i["file"]].append(i)
    ver = {}
    for p, f in files.items():
        checks = verify.static_checks(by_file[p], f["status"], f.get("message"))
        checks = [dict(c, summary=c["summary"].replace("The changed file parses.", "The changed file is valid YAML."))
                  for c in checks]
        if f.get("fixed") is not None:
            checks.append(verify.check("tests", "not_run", "The workflows were not run here; CI runs them on the pull request."))
        ver[p] = {"checks": checks, **verify.overall(checks)}
    items = []
    for i in result.get("issues", []):
        f = files.get(i["file"], {})
        c = card({k: i.get(k) for k in ("rule_id", "file", "line", "message", "severity")}, f.get("original"))
        fixed = i["status"] == "fixed"
        items.append({
            "issue": i["id"], "file": i["file"], "line": c["line"], "rule_id": i["rule_id"], "status": i["status"],
            "kind": "guardrail", "rule_name": c["rule_name"], "message": c["message"],
            "finding": c["finding"], "rationale": c["rationale"], "remediation": c["remediation"],
            "production_impact": c["production_impact"], "reliability": c["reliability"], "accuracy": c["accuracy"],
            "diff": hunks_for_line(f["diff"], c["line"]) if fixed and f.get("diff") else "",
            "explanation": {"ai": [], "source": None, "expected_change": c["remediation"]["action"]} if fixed else None,
            "not_fixed_reason": i.get("reason") if not fixed else None,
            "verification": ver.get(i["file"]),
        })
    statuses = [v["status"] for p, v in ver.items() if files[p].get("fixed") is not None]
    return {"flow": ["Finding", "SOT", "What to Fix", "Results"], "items": items, "files": ver,
            "summary": {s: statuses.count(s) for s in ("passed", "failed", "not_verified")},
            "model": None, "prompt_version": None, "kind": "guardrails"}
