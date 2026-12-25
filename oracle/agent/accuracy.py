"""Simple accuracy lines for the AI Agent's Results step (website, chat, CLI).

Each line is "a of b ... = p%" with a one-sentence meaning; `metrics` says how
every number is calculated and on what data. Numbers come only from recorded
data (oracle/agent/reliability.py, reports/guardrails); when nothing was
measured, the line says so instead of showing a number.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from . import reliability

ROOT = Path(__file__).resolve().parents[2]
GUARD_FIX = ROOT / "reports" / "guardrails" / "autofix-real-repos.json"


def line(label: str, num: int, den: int, text: str) -> dict:
    pct = round(100 * num / den, 1) if den else None
    return {"label": label, "numerator": num, "denominator": den, "percent": pct,
            "formula": f"{num} ÷ {den} = {pct}%" if den else None, "text": text}


def not_measured(label: str, text: str, kind: str = "no_data") -> dict:
    """A line without a number. kind: "manual" (fixed by hand, so there is nothing to measure) or "no_data"."""
    return {"label": label, "numerator": None, "denominator": None, "percent": None, "formula": None, "text": text,
            "kind": kind}


def for_code(rule_id: str, path: str | None) -> dict:
    """Cloud cost rules: scan precision (hand-labelled real repos) and AI fix quality (LLM benchmark)."""
    scan, fix, metrics = [], [], []
    det = reliability.detection(rule_id, path)
    if det.get("available"):
        m = det[det["best"]]
        rule, _, where = m["scope"].partition(", ")
        scan.append(line("Scan accuracy", m["numerator"], m["denominator"],
                         f"{m['numerator']} of {m['denominator']} {rule} findings checked by hand"
                         + (f" ({where})" if where else "") + " were real problems."))
        meta = reliability._real_repo_meta()
        metrics.append({"name": "Scan accuracy (precision)",
                        "formula": "real findings ÷ findings checked by hand",
                        "based_on": f"every {rule_id} finding from {meta['repos']} public GitHub repositories (scanned "
                                    f"{meta['scanned']}), each judged real or false alarm by a reviewer",
                        "source": m["source"]})
    else:
        scan.append(not_measured("Scan accuracy", det.get("reason", "not measured")))
    q = reliability.fix_quality(rule_id, path)
    if q.get("available"):
        t = q["tests_pass"]
        fix.append(line("Fix accuracy (code still works)", t["numerator"], t["denominator"],
                        f"{t['numerator']} of {t['denominator']} benchmark tasks still passed their tests after the AI fix."))
        if q.get("rule"):
            r = q["rule"]
            fix.append(line("Fix accuracy (problem removed)", r["numerator"], r["denominator"],
                            f"{r['numerator']} of {r['denominator']} {rule_id} findings were gone after the AI fix."))
        metrics.append({"name": "Fix accuracy (code still works)",
                        "formula": "benchmark tasks whose tests pass after the fix ÷ benchmark tasks fixed",
                        "based_on": f"the same AI prompt run with {q['model']} on {q['date']} over {t['denominator']} "
                                    "benchmark tasks; each task's tests ran on a cloud emulator after the fix",
                        "source": t["source"]})
        metrics.append({"name": "Fix accuracy (problem removed)",
                        "formula": "findings gone when the fixed file is scanned again ÷ findings before the fix",
                        "based_on": f"all {rule_id} findings in that benchmark run", "source": "reports/llm-accuracy/few-shot.json"})
    else:
        fix.append(not_measured("Fix accuracy", q.get("reason", "not measured")))
    metrics.append({"name": "This run",
                    "formula": "findings gone when your fixed file is scanned again ÷ findings in that file",
                    "based_on": "the fix generated for your code in this session", "source": "re-scan after the fix"})
    return {"scan": scan, "fix": fix, "metrics": metrics, "by": "AI Agent (LLM) for fixes; static rule for detection"}


@lru_cache(maxsize=1)
def _workflow_detection() -> dict | None:
    """Per-rule precision and recall of the workflow check on the labelled set (runs live, a few ms)."""
    try:
        from bench.workflow_accuracy import measure
        return measure()
    except Exception:  # noqa: BLE001 - benchmark files absent in an installed package
        return None


@lru_cache(maxsize=32)
def _workflow_fix_on_corpus(rule_id: str) -> tuple[int, int] | None:
    """(fixed, found) for `rule_id` when the automatic workflow fix runs on the labelled set (offline)."""
    try:
        from bench.workflow_accuracy import CORPUS
        from cloudsmell_polyglot import workflow_fix as wf

        def offline(_repo):  # no network: pinning to SHAs is not part of this measure
            raise OSError("offline")
        resolver = wf.RefResolver(fetch_refs=offline, fetch_file=lambda *a: None)
        fixed = found = 0
        for f in sorted(CORPUS.glob("*.yml")):
            state = wf.fix_repository({f".github/workflows/{f.name}": f.read_text(encoding="utf-8")}, resolver=resolver)
            mine = [i for i in state.issues if i.rule_id == rule_id]
            found += len(mine)
            fixed += sum(i.status == "fixed" for i in mine)
        return (fixed, found) if found else None
    except Exception:  # noqa: BLE001 - benchmark files absent in an installed package
        return None


@lru_cache(maxsize=1)
def _guard_fix() -> dict | None:
    return json.loads(GUARD_FIX.read_text(encoding="utf-8")) if GUARD_FIX.is_file() else None


def for_guardrail(rule_id: str, *, auto: bool = True) -> dict:
    """GitHub Actions rules: detection measured on a labelled workflow set; fixes on real repositories."""
    scan, fix, metrics = [], [], []
    det = _workflow_detection()
    rule = (det or {}).get("by_rule", {}).get(rule_id)
    if rule:
        tp, fp = rule["true_positives"], rule["false_positives"]
        scan.append(line("Scan accuracy (labelled test set)", tp, tp + fp,
                         f"{tp} of {tp + fp} {rule_id} findings on {det['workflows']} labelled example workflows were "
                         f"real problems; {rule['false_negatives']} marked problem(s) were missed."))
        scan.append(line("Scan accuracy (all workflow rules)", det["true_positives"], det["findings"],
                         f"{det['true_positives']} of {det['findings']} findings on the same labelled set were real problems. "
                         "Not yet checked by hand on real repositories."))
    else:
        scan.append(not_measured(
            "Scan accuracy",
            f"Not measured yet: the labelled workflow set has no {rule_id} example."))
    data = _guard_fix()
    if data:
        repos = len(data["repos"])
        found = sum(r["findings"] for r in data["repos"])
        fixed = sum(r["fixed"] for r in data["repos"])
        per = data["per_rule"].get(rule_id)
        if not auto:
            fix.append(not_measured(f"Fix ({rule_id})", "Manual fix: this change needs your decision, so the AI Agent "
                                    "does not change it and there is no fix accuracy to measure.", kind="manual"))
        elif per and per[1]:
            fix.append(line(f"Fix accuracy ({rule_id})", per[0], per[1],
                            f"{per[0]} of {per[1]} {rule_id} findings on {repos} real repositories were fixed automatically."))
        elif (c := _workflow_fix_on_corpus(rule_id)):
            fix.append(line(f"Fix accuracy ({rule_id}, labelled test set)", c[0], c[1],
                            f"{c[0]} of {c[1]} {rule_id} findings in the labelled example workflows were fixed automatically "
                            f"(it did not occur in the {repos} real repositories)."))
        else:
            fix.append(not_measured(f"Fix accuracy ({rule_id})", f"No {rule_id} findings occurred in the {repos} test repositories."))
        fix.append(line("Fix accuracy (all workflow rules)", fixed, found,
                        f"{fixed} of {found} workflow findings on {repos} real repositories were fixed automatically."))
        metrics.append({"name": "Fix accuracy",
                        "formula": "findings gone when the fixed workflows are checked again ÷ findings before",
                        "based_on": f"{repos} public GitHub repositories with workflows (checked {data['checked']}); a fix "
                                    "counts only if the file is still valid YAML and no new finding appears",
                        "source": "reports/guardrails/autofix-real-repos.json, docs/guardrails.md"})
    if det:
        metrics.append({"name": "Scan accuracy (precision)",
                        "formula": "findings on a line marked with that rule ÷ all findings",
                        "based_on": f"{det['workflows']} example workflows and repositories where every real problem is "
                                    "marked by hand (`# smell: GHA-xxx`), including tricky clean cases; it checks the rule "
                                    "does what it says, it is not a real-world figure",
                        "source": "bench/workflow_corpus, bench/workflow_accuracy.py"})
    metrics.append({"name": "This run",
                    "formula": "findings gone when your fixed workflows are checked again ÷ findings in that file",
                    "based_on": "the fix generated for your repository in this session", "source": "re-check after the fix"})
    return {"scan": scan, "fix": fix, "metrics": metrics,
            "by": "exact rule-based edits (no AI) for fixes; static rule for detection"}
