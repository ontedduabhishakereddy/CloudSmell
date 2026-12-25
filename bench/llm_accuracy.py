"""Measure how accurately the LLM fixer fixes cloud smells.

Runs the same fixer the web UI's "Fix All" uses (oracle.autofix.fix_all) on a
fixed test set and scores the result three ways:

1. Static: share of issues the re-scan confirms are gone, files that still
   parse, and no new smells (fix_all rejects those itself).
2. Behaviour: for the 25 benchmark tasks (Python), the task's own tests are run
   on the fixed code in the emulator (moto). A fix is "correct" only if every
   test passes; API calls before/after are recorded.
3. Cost: tokens sent and received, from the provider's usage reports.

Two conditions are compared on the same model: without worked examples
(zero-shot) and with them (few-shot, oracle/fix_examples.py).

  python -m bench.llm_accuracy run --condition few-shot      # or zero-shot
  python -m bench.llm_accuracy report                        # docs/llm-accuracy.md

Results: reports/llm-accuracy/<condition>.json. The model is the one in
.cloudcostguard.yml (llm:), with keys read from the environment or .env.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

from cloudsmell_polyglot.config import load_config
from oracle.autofix import fix_all
from oracle.emulator import Emulator
from oracle.harness import run_tests_and_count_calls
from oracle.llm import make_llm, sum_usage, usage_of

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "reports" / "llm-accuracy"
DOC = ROOT / "docs" / "llm-accuracy.md"
TASKS = ROOT / "bench" / "tasks"
NAIVE = ROOT / "tests" / "fixtures" / "naive"
SAMPLE_DIRS = ["examples/bad_app", "examples/ts_bad_app", "examples/java_bad_app", "examples/cs_bad_app"]
# condition -> (send examples?, rules with examples or None for the default EXAMPLE_RULES)
CONDITIONS = {"zero-shot": (False, None), "few-shot": (True, None), "few-shot-all": (True, "all")}
HISTORY = ["zero-shot-v1", "few-shot-all"]  # first round, before the CS-001 order guidance
LANG = {".py": "Python", ".ts": "TypeScript", ".java": "Java", ".cs": "C#"}


def _load_dotenv() -> None:
    env = ROOT / ".env"
    if env.is_file():
        for line in env.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.removeprefix("export ").split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip("'\""))


def test_set() -> list[dict]:
    """[{id, path, source, task_dir|None}] — 25 naive task solutions + the sample bad apps."""
    items = []
    for d in sorted(NAIVE.glob("task*")):
        items.append({"id": d.name, "path": "handler.py", "source": (d / "handler.py").read_text(), "task": d.name})
    for sd in SAMPLE_DIRS:
        for f in sorted((ROOT / sd).iterdir()):
            if f.suffix in LANG:
                items.append({"id": f"{Path(sd).name}/{f.name}", "path": f.name, "source": f.read_text(), "task": None})
    return items


def _run_tests(task: str, code: str, emu: Emulator) -> dict:
    with tempfile.TemporaryDirectory(prefix="ccg-acc-") as tmp:
        d = Path(tmp, "solution")
        d.mkdir()
        (d / "handler.py").write_text(code)
        r = run_tests_and_count_calls(TASKS / task, d, emu)
    return {"tests_pass": r.tests_pass, "passed": r.passed, "failed": r.failed + r.errors, "calls": r.call_count}


def cmd_run(args) -> int:
    _load_dotenv()
    cfg = load_config(ROOT).llm
    llm = make_llm(cfg)
    use_examples, which = CONDITIONS[args.condition]
    if which == "all":
        from oracle import fix_examples
        fix_examples.EXAMPLE_RULES = fix_examples.ALL_RULES
    items = test_set()
    if args.only:
        items = [i for i in items if args.only in i["id"]]
    OUT.mkdir(parents=True, exist_ok=True)
    results = []
    with Emulator("moto") as emu:
        for n, it in enumerate(items, 1):
            before_usage = len(usage_of(llm))
            t0 = time.monotonic()
            state = fix_all({it["path"]: it["source"]}, llm, max_attempts=args.attempts, examples=use_examples)
            seconds = round(time.monotonic() - t0, 1)
            usage = sum_usage(usage_of(llm)[before_usage:])
            ff = state.files[0] if state.files else None
            issues = [{"rule_id": i.rule_id, "line": i.line, "status": i.status, "reason": i.reason} for i in state.issues]
            row = {
                "id": it["id"], "language": LANG[Path(it["path"]).suffix], "issues": issues,
                "fixed": sum(i["status"] == "fixed" for i in issues), "total": len(issues),
                "file_status": ff.status if ff else "clean", "attempts": ff.attempts if ff else 0,
                "message": ff.message if ff else None, "seconds": seconds, "usage": usage,
                "fixed_source": ff.fixed if ff else None,
            }
            if it["task"]:
                row["before"] = _run_tests(it["task"], it["source"], emu)
                row["after"] = _run_tests(it["task"], ff.fixed, emu) if ff and ff.fixed else None
            results.append(row)
            after = row.get("after")
            print(f"[{n}/{len(items)}] {it['id']}: {row['fixed']}/{row['total']} fixed"
                  + (f", tests {'pass' if after and after['tests_pass'] else 'FAIL' if after else 'n/a'}" if it["task"] else "")
                  + f", {usage['total_tokens']} tokens, {seconds}s", file=sys.stderr)
            if "LLM unavailable" in (row["message"] or ""):
                print("  LLM unavailable; waiting 60s before the next file", file=sys.stderr)
                time.sleep(60)
            elif args.pause:
                time.sleep(args.pause)
    out = {"condition": args.condition, "model": cfg.model, "provider": cfg.provider, "date": str(date.today()),
           "max_attempts": args.attempts, "results": results}
    (OUT / f"{args.condition}.json").write_text(json.dumps(out, indent=2) + "\n")
    return 0


def _metrics(data: dict) -> dict:
    rs = data["results"]
    issues = [i for r in rs for i in r["issues"]]
    attempted = [i for i in issues if "not attempted" not in (i["reason"] or "") and "LLM unavailable" not in (i["reason"] or "")]
    tasks = [r for r in rs if "before" in r]
    correct = [r for r in tasks if r.get("after") and r["after"]["tests_pass"]]
    broke = [r for r in tasks if r["before"]["tests_pass"] and r.get("after") and not r["after"]["tests_pass"]]
    repaired = [r for r in tasks if not r["before"]["tests_pass"] and r.get("after") and r["after"]["tests_pass"]]
    accepted = [r for r in correct if r["fixed"] == r["total"]]
    calls_b = sum(r["before"]["calls"] for r in correct)
    calls_a = sum(r["after"]["calls"] for r in correct)
    tokens = sum(r["usage"]["total_tokens"] for r in rs)
    by_rule, by_lang = {}, {}
    for r in rs:
        for i in r["issues"]:
            by_rule.setdefault(i["rule_id"], [0, 0])
            by_rule[i["rule_id"]][0] += i["status"] == "fixed"
            by_rule[i["rule_id"]][1] += 1
        by_lang.setdefault(r["language"], [0, 0])
        by_lang[r["language"]][0] += r["fixed"]
        by_lang[r["language"]][1] += r["total"]
    return {
        "issues": len(issues), "fixed": sum(i["status"] == "fixed" for i in issues), "attempted": len(attempted),
        "files": len(rs), "tasks": len(tasks), "tests_pass_after": len(correct), "fully_fixed_and_correct": len(accepted),
        "broke": len(broke), "repaired": len(repaired), "calls_before": calls_b, "calls_after": calls_a,
        "tokens": tokens, "llm_calls": sum(r["usage"]["calls"] for r in rs), "by_rule": by_rule, "by_lang": by_lang,
        "unavailable": len(issues) - len(attempted),
    }


def _pct(a: int, b: int) -> str:
    return f"{100 * a / b:.1f}%" if b else "—"


def cmd_report(_args) -> int:
    order = ["zero-shot", "few-shot", *HISTORY, "few-shot-all"]
    runs = {c: json.loads((OUT / f"{c}.json").read_text()) for c in dict.fromkeys(order) if (OUT / f"{c}.json").exists()}
    if not runs:
        print("no results; run `python -m bench.llm_accuracy run` first", file=sys.stderr)
        return 1
    m = {c: _metrics(d) for c, d in runs.items()}
    any_run = next(iter(runs.values()))
    cols = list(runs)
    w = []
    w.append("# LLM fixer accuracy\n")
    w.append("How well the LLM fixer (the **Fix All** button) fixes cloud smells, measured on a fixed test set, "
             f"and how much the worked examples help. Model: `{any_run['model']}` (provider setting `{any_run['provider']}`), "
             f"up to {any_run['max_attempts']} attempts per file, measured {any_run['date']}.\n")
    w.append("## How the LLM is taught\n")
    w.append("The model is not retrained (fine-tuning is not available for these hosted models and would tie us to one "
             "model). It is taught inside each request, which works with any model:\n")
    w.append("1. **Instructions** (system prompt): keep behaviour, change only what is needed, answer with SEARCH/REPLACE edits.")
    w.append("2. **Rule guidance**: for each smell found, the fix pattern with the service's limits "
             "(e.g. BatchGetItem 100 keys and UnprocessedKeys, SendMessageBatch 10 entries and Failed).")
    w.append("3. **Worked examples (few-shot)**: realistic before/after fixes written like a senior engineer would "
             "(`oracle/fix_examples.py`: one per rule and language, 12 in all, each verified by "
             "`tests/test_fix_examples.py`). Fix All sends only the CS-001 example for the file's language "
             "(one per request): the results below show that is where examples help.")
    w.append("4. **Verification loop**: every answer is re-scanned and parsed; an answer that does not parse, leaves the "
             "smell, or adds a new one is rejected and the model is told why (up to 3 attempts). Nothing unverified is accepted.\n")
    w.append("## Test set\n")
    w.append(f"{any_run and m[cols[0]]['files']} files with {m[cols[0]]['issues']} cloud smells, in four languages:\n")
    w.append("- 25 benchmark tasks (`tests/fixtures/naive/task001..025`): tutorial-style Python solutions with smells. "
             "Each has its own tests, so a fix can be checked for **correct behaviour**, not just for the smell going away.")
    w.append("- The sample \"bad apps\" (`examples/*bad_app`): Python, TypeScript, Java and C#.\n")
    w.append("## Conditions compared\n")
    w.append("| Column | Worked examples | CS-001 order guidance | Notes |")
    w.append("|--------|-----------------|-----------------------|-------|")
    desc = {
        "zero-shot": ("none", "yes", "final prompt without examples"),
        "few-shot": ("CS-001 only (1 per request)", "yes", "**final setting used by Fix All**"),
        "zero-shot-v1": ("none", "no", "first round"),
        "few-shot-all": ("all rules (up to 3 per request)", "no", "first round"),
    }
    for c in cols:
        e, g, n = desc.get(c, ("?", "?", ""))
        w.append(f"| {c} | {e} | {g} | {n} |")
    w.append("")
    w.append("## Results\n")
    w.append("| Measure | " + " | ".join(cols) + " |")
    w.append("|---------|" + "|".join("---:" for _ in cols) + "|")

    def row(name, f):
        w.append(f"| {name} | " + " | ".join(f(m[c]) for c in cols) + " |")

    row("Issues fixed (re-scan confirms)", lambda x: f"{_pct(x['fixed'], x['issues'])} ({x['fixed']}/{x['issues']})")
    row("Tasks whose tests pass after the fix", lambda x: f"{_pct(x['tests_pass_after'], x['tasks'])} ({x['tests_pass_after']}/{x['tasks']})")
    row("Tasks fully fixed **and** tests pass", lambda x: f"{_pct(x['fully_fixed_and_correct'], x['tasks'])} ({x['fully_fixed_and_correct']}/{x['tasks']})")
    row("Fixes that broke passing tests", lambda x: str(x["broke"]))
    row("Cloud API calls (tasks that pass)", lambda x: f"{x['calls_before']} → {x['calls_after']}")
    row("LLM requests", lambda x: str(x["llm_calls"]))
    row("Tokens (in + out)", lambda x: f"{x['tokens']:,}")
    row("Tokens per fixed issue", lambda x: f"{x['tokens'] // x['fixed']:,}" if x["fixed"] else "—")
    w.append("")
    if any(m[c]["unavailable"] for c in cols):
        w.append("> Some issues were not attempted because the LLM provider was unavailable (rate limit); they count as not fixed: "
                 + ", ".join(f"{c}: {m[c]['unavailable']}" for c in cols) + ".\n")
    for title, key in (("By rule", "by_rule"), ("By language", "by_lang")):
        w.append(f"### {title}\n")
        keys = sorted({k for c in cols for k in m[c][key]})
        w.append(f"| {title.split()[1].capitalize()} | " + " | ".join(cols) + " |")
        w.append("|------|" + "|".join("---:" for _ in cols) + "|")
        for k in keys:
            w.append(f"| {k} | " + " | ".join(
                f"{_pct(*m[c][key].get(k, [0, 0]))} ({m[c][key].get(k, [0, 0])[0]}/{m[c][key].get(k, [0, 0])[1]})" for c in cols) + " |")
        w.append("")
    notes = OUT / "notes.md"
    if notes.exists():
        w.append(notes.read_text().strip() + "\n")
    w.append("## Per file\n")
    w.append("| File | Language | " + " | ".join(cols) + " |")
    w.append("|------|----------|" + "|".join("---" for _ in cols) + "|")
    ids = [r["id"] for r in runs[cols[0]]["results"]]
    for fid in ids:
        cells = []
        for c in cols:
            r = next((x for x in runs[c]["results"] if x["id"] == fid), None)
            if not r:
                cells.append("—")
                continue
            t = f"{r['fixed']}/{r['total']} fixed"
            if "before" in r:
                t += ", tests " + ("pass" if r.get("after") and r["after"]["tests_pass"] else "fail")
            cells.append(t)
        lang = next(r["language"] for r in runs[cols[0]]["results"] if r["id"] == fid)
        w.append(f"| `{fid}` | {lang} | " + " | ".join(cells) + " |")
    w.append("")
    w.append("## How to reproduce\n")
    w.append("```bash\npython -m bench.llm_accuracy run --condition zero-shot\n"
             "python -m bench.llm_accuracy run --condition few-shot\npython -m bench.llm_accuracy report\n```\n")
    w.append("Results vary a little between runs (the model is not deterministic), and between models; re-run after "
             "changing the model in `.cloudcostguard.yml`. Raw results, including every fixed file, are in "
             "`reports/llm-accuracy/`.\n")
    DOC.write_text("\n".join(w) + "\n")
    print(f"wrote {DOC}", file=sys.stderr)
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m bench.llm_accuracy", description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--condition", choices=list(CONDITIONS), required=True)
    r.add_argument("--attempts", type=int, default=3)
    r.add_argument("--pause", type=float, default=4.0, help="seconds between files (free-tier rate limits)")
    r.add_argument("--only", help="only test items whose id contains this text")
    r.set_defaults(func=cmd_run)
    sub.add_parser("report").set_defaults(func=cmd_report)
    a = p.parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
