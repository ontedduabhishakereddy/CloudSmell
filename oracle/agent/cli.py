"""`cloudsmell agent ...`: the agent in the terminal (client spec "AI Agent", Dec 2026).

    cloudsmell agent explain <folder> [--finding F3] [--format text|json]
        Scan and explain every finding: Finding -> SOT -> What to Fix ->
        Results (accuracy). Static rules only; no LLM, no code run.

    cloudsmell agent fix <folder> [--patch FILE] [--apply] [--yes] [--format text|json]
        Ask before sending code to the LLM, generate fixes, verify them
        (re-scan and syntax; with verify.test_command in .cloudcostguard.yml also the
        tests before and after, counting emulator API calls), print
        Finding -> SOT -> What to Fix -> Results and write a patch
        file. Files change only with --apply, after a second yes.

    cloudsmell agent overview
        Scope, what is sent to the LLM, reliability figures and how they are measured.

Every recommendation, fix, verification and approval is appended to the audit
trail, <folder>/.cloudcostguard/audit.jsonl.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from cloudsmell_polyglot.config import ConfigError, load_config
from cloudsmell_polyglot.engine import scan
from cloudsmell_polyglot.plugins import PLUGINS

from . import core, verify
from .audit import AuditLog

AUDIT_PATH = Path(".cloudcostguard") / "audit.jsonl"


def _ask(question: str, assume_yes: bool) -> bool:
    if assume_yes:
        print(f"{question} [y/N] y (--yes)")
        return True
    if not sys.stdin.isatty():
        print(f"{question} [y/N] no (not a terminal; pass --yes to confirm)")
        return False
    return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")


def _scan_folder(root: Path) -> tuple[dict, dict[str, str], object]:
    """(scan result in the website's shape, {relative path: source} of files with findings, config)."""
    cfg = load_config(root)
    found = scan([str(root)])
    kept, waived = cfg.apply(found)

    def rel(p: str) -> str:
        try:
            return Path(p).resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            return p

    findings = [{**f.to_dict(), "file": rel(f.file)} for f in kept]
    result = {
        "findings": findings,
        "waived": [{**f.to_dict(), "file": rel(f.file), "reason": w.reason} for f, w in waived],
        "waivers": [{"file": w.file, "rule": w.rule, "line": w.line, "reason": w.reason} for w in cfg.waivers],
        "summary": {"total": len(findings)},
    }
    files = {}
    for path in sorted({f["file"] for f in findings} | {f["file"] for f in result["waived"]}):
        p = root / path
        if p.suffix in PLUGINS and p.is_file():
            files[path] = p.read_text(encoding="utf-8", errors="replace")
    return result, files, cfg


# ---------------------------------------------------------------- printing

def _pct(m: dict | None) -> str:
    if not m or m.get("percent") is None:
        return "no data"
    return f"{m['percent']}% ({m['numerator']}/{m['denominator']}, {m['scope']})"


def _wrap(label: str, text: str | None) -> str:
    return f"  {label:<19}{text}" if text else ""


def print_card(c: dict) -> None:
    ev = c["finding"]["evidence"]
    print(f"\n{c['id']}  {c['file']}:{c['line']}  {c['rule_id']} {c['rule_name']} [{c['severity']}]")
    print(_wrap("Finding:", c["message"]))
    if ev.get("snippet"):
        for ln in ev["snippet"]["lines"]:
            mark = ">" if ln["n"] == c["line"] else " "
            print(f"    {mark} {ln['n']:>4} | {ln['text']}")
    if ev.get("test_code"):
        print(_wrap("", "This is test code: usually low impact."))
    r = c["rationale"]
    print(_wrap("SOT:", r["why"]))
    for k, v in (r.get("impact") or {}).items():
        print(f"    - {k}: {v}")
    m = c["remediation"]
    print(_wrap("What to fix:", m["action"]))
    for s in m.get("steps") or []:
        print(f"    - {s}")
    print(_wrap("Basis:", m.get("basis")))
    p = c["production_impact"]
    print("  Production impact:")
    for s in p.get("expected") or []:
        print(f"    + {s}")
    for s in p.get("risks") or []:
        print(f"    ! {s}")
    print("    Check in staging/production: " + "; ".join(p.get("checks") or []))
    print(f"    {p['disclaimer']}")
    det, fix = c["reliability"]["detection"], c["reliability"]["fix"]
    if det.get("available"):
        print(_wrap("Detection:", f"precision {_pct(det[det['best']])}" + (f". {det['note']}" if det.get("note") else "")))
    if fix.get("available"):
        print(_wrap("Fix quality:", f"tests pass on {_pct(fix['tests_pass'])}, {fix['model']}, {fix['date']} "
                                    "(benchmark, not this code)"))


def print_verification(v: dict | None) -> None:
    if not v:
        return
    print(f"  Verification:      {v['status'].upper().replace('_', ' ')}: {v['summary']}")
    for chk in v.get("checks") or []:
        print(f"    - {chk['name']}: {chk['status']}: {chk['summary']}")


# ---------------------------------------------------------------- commands

def cmd_explain(args) -> int:
    root = Path(args.folder)
    result, files, _ = _scan_folder(root)
    analysis = core.analyze(files, result, audit=AuditLog(root / AUDIT_PATH), surface="cli")
    cards = analysis["cards"]
    if args.finding:
        cards = [c for c in cards if c["id"] == args.finding.upper()]
        if not cards:
            print(f"cloudsmell: no finding {args.finding} (there are {len(analysis['cards'])})", file=sys.stderr)
            return 2
    if args.format == "json":
        json.dump({**analysis, "cards": cards}, sys.stdout, indent=2, ensure_ascii=False)
        print()
        return 0
    s = analysis["summary"]
    print(f"CloudCostGuard agent: {s['findings']} finding(s), {s['waived']} waived, {s['in_test_code']} in test code. "
          f"{analysis['detection_source']}")
    for c in cards:
        print_card(c)
    print(f"\nAnalysis {analysis['id']}; audit trail: {root / AUDIT_PATH}")
    if cards:
        print(f"Next: cloudsmell agent fix {args.folder}  (asks before anything is sent to the LLM)")
    return 0


def cmd_fix(args) -> int:
    from oracle.autofix import PROMPT_VERSION, fix_all
    from oracle.llm import LLMError, make_llm, sum_usage, usage_of

    root = Path(args.folder)
    audit = AuditLog(root / AUDIT_PATH)
    result, files, cfg = _scan_folder(root)
    analysis = core.analysis_id(files, repr(result["waivers"]))
    core.analyze(files, result, audit=audit, surface="cli")
    if not result["findings"]:
        print("No findings to fix.")
        return 0
    to_send = {p: c for p, c in files.items() if any(f["file"] == p for f in result["findings"])}
    model = cfg.llm.model
    print(f"{len(result['findings'])} finding(s) in {len(to_send)} file(s). The fix sends these files (secrets "
          f"replaced), the findings and the fix guidance to {model} via {cfg.llm.provider}.")
    if not _ask("Generate fixes with the LLM?", args.yes):
        print("Stopped; nothing was sent.")
        return 0
    try:
        llm = make_llm(cfg.llm)
    except LLMError as e:
        print(f"cloudsmell: {e}", file=sys.stderr)
        return 2
    audit.record("approval", analysis=analysis, action="start_fix", surface="cli", files=len(to_send), model=model,
                 provider=cfg.llm.provider, prompt_version=PROMPT_VERSION)

    def progress(state, message):
        if message and not args.quiet:
            print(f"  … {message}", file=sys.stderr)

    state = fix_all(to_send, llm, max_attempts=cfg.llm.max_attempts, on_update=progress, waivers=cfg.waivers)
    fixed = {f.path: f.fixed for f in state.files if f.fixed is not None}
    local = None
    if fixed:
        print("Verifying: " + (f"running `{cfg.verify.test_command}` before and after the fix…"
                               if cfg.verify.test_command else "re-scan and syntax only (no verify.test_command)."),
              file=sys.stderr)
        checks = verify.verify_local(root, fixed, cfg.verify)
        local = {p: checks for p in fixed}
    out = {**state.to_dict(), "model": model, "provider": cfg.llm.provider, "prompt_version": PROMPT_VERSION,
           "usage": sum_usage(usage_of(llm)), "analysis": analysis}
    report = core.fix_report(out, local_checks=local, remote=False)
    job = "cli-" + analysis[2:10]
    core.record_fix(audit, job, out, report, provider=cfg.llm.provider, analysis=analysis)

    patch = "".join(f.diff for f in state.files if f.fixed is not None)
    patch_path = Path(args.patch) if args.patch else root / ".cloudcostguard" / f"fix-{analysis}.patch"
    if patch:
        patch_path.parent.mkdir(parents=True, exist_ok=True)
        patch_path.write_text(patch, encoding="utf-8")

    if args.format == "json":
        json.dump({"report": report, "patch": str(patch_path) if patch else None}, sys.stdout, indent=2,
                  ensure_ascii=False)
        print()
    else:
        for it in report["items"]:
            print(f"\n{it['file']}:{it['line']}  {it['rule_id']}  {it['status'].upper().replace('_', ' ')}")
            print(_wrap("Finding:", it["finding"]["summary"]))
            print(_wrap("Why:", it["rationale"]["why"]))
            print(_wrap("Expected change:", it["remediation"]["action"]))
            if it["explanation"] and it["explanation"]["ai"]:
                print(_wrap("AI says:", " ".join(it["explanation"]["ai"])))
            if it["not_fixed_reason"]:
                print(_wrap("Not fixed:", it["not_fixed_reason"]))
            if it["diff"]:
                print("  Proposed diff:")
                print("\n".join("    " + ln for ln in it["diff"].splitlines()))
            print_verification(it["verification"])
        s = report["summary"]
        print(f"\nVerification: {s['passed']} file(s) passed, {s['failed']} failed, {s['not_verified']} not verified.")
        print(core.knowledge.DISCLAIMER)
        if patch:
            print(f"Patch: {patch_path}  (review it; apply with `git apply {patch_path}` or --apply)")
        u = out["usage"]
        if u.get("calls"):
            print(f"LLM: {model}, {u['calls']} call(s), {u['total_tokens']:,} tokens. Audit trail: {root / AUDIT_PATH}")

    if not fixed:
        return 1
    failed = [p for p, v in report["files"].items() if v["status"] == "failed"]
    if args.apply:
        safe = {p: c for p, c in fixed.items() if p not in failed}
        if failed:
            print(f"Not applying {len(failed)} file(s) whose verification failed: {', '.join(failed)}")
        if safe and _ask(f"Write the fix to {len(safe)} file(s) in {root}?", args.yes):
            for p, c in safe.items():
                (root / p).write_text(c, encoding="utf-8")
            audit.record("approval", analysis=analysis, action="apply_fix", surface="cli", fix_job=job,
                         files=sorted(safe))
            print(f"Wrote {len(safe)} file(s). Nothing was committed or pushed.")
        else:
            print("No files were changed.")
    return 1 if failed else 0


def cmd_overview(args) -> int:
    o = core.overview()
    if args.format == "json":
        json.dump(o, sys.stdout, indent=2, ensure_ascii=False)
        print()
        return 0
    sc = o["scope"]
    print("Scope:", json.dumps(sc, ensure_ascii=False, indent=1))
    print("\nWhat is sent to the LLM:", json.dumps(o["llm_data"], ensure_ascii=False, indent=1))
    print("\nApproval:")
    for a in o["approval"]:
        print(f"  - {a}")
    print("\nReliability (see docs/real-repo-results.md and docs/llm-accuracy.md for the method):")
    det = o["reliability"].get("detection") or {}
    if det.get("overall"):
        print(f"  Detection precision: {_pct(det['overall'])}")
    fix = (o["reliability"].get("fix") or {}).get("overall") or {}
    if fix.get("tests_pass"):
        print(f"  Fix quality: tests pass on {_pct(fix['tests_pass'])}")
    return 0


def add_parser(sub) -> None:
    p = sub.add_parser("agent", help="explain findings and propose verified fixes (Finding -> SOT -> What to "
                                     "Fix -> Results)")
    asub = p.add_subparsers(dest="agent_command", required=True)
    e = asub.add_parser("explain", aliases=["scan"], help="scan a folder and explain every finding (no LLM)")
    e.add_argument("folder")
    e.add_argument("--finding", help="only this finding, e.g. F3")
    e.add_argument("--format", choices=["text", "json"], default="text")
    f = asub.add_parser("fix", help="propose fixes with the LLM, verify them and write a patch (asks first)")
    f.add_argument("folder")
    f.add_argument("--patch", help="patch file (default: <folder>/.cloudcostguard/fix-<analysis>.patch)")
    f.add_argument("--apply", action="store_true", help="write verified fixes to the files (asks again)")
    f.add_argument("--yes", action="store_true", help="answer yes to the questions (for scripts)")
    f.add_argument("--quiet", action="store_true", help="no progress messages")
    f.add_argument("--format", choices=["text", "json"], default="text")
    o = asub.add_parser("overview", help="scope, LLM data policy and reliability figures")
    o.add_argument("--format", choices=["text", "json"], default="text")


def run(args: argparse.Namespace) -> int:
    try:
        if args.agent_command == "overview":
            return cmd_overview(args)
        if not Path(args.folder).is_dir():
            print(f"cloudsmell: not a folder: {args.folder}", file=sys.stderr)
            return 2
        return cmd_fix(args) if args.agent_command == "fix" else cmd_explain(args)
    except ConfigError as e:
        print(f"cloudsmell: {e}", file=sys.stderr)
        return 2
