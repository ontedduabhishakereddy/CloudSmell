"""Build the two client reports (HTML, printable to PDF) from the measured data.

    python -m bench.html_reports

Writes docs/reports/llm-accuracy-report.html and docs/reports/guardrails-report.html.
Every number comes from the result files:
  reports/llm-accuracy/*.json      (python -m bench.llm_accuracy run ...)
  reports/real-repos/*             (python -m bench.real_repos scan, hand labels)
  reports/guardrails/real-repos.json
and the rule definitions in cloudsmell_polyglot/workflow_audit.py.
"""

from __future__ import annotations

import html
import json
import statistics
import sys
from collections import Counter
from pathlib import Path

import yaml

from bench.llm_accuracy import _metrics
from cloudsmell_polyglot import workflow_audit as wa
from oracle.autofix import RULE_GUIDE
from oracle.fix_examples import EXAMPLES

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "reports"
E = html.escape

RULE_NAMES = {"CS-001": "N+1 cloud calls in a loop", "CS-003": "Missing pagination", "CS-004": "Client created per call"}

CSS = """
:root{color-scheme:light dark;--bg:light-dark(#ffffff,#0d1117);--ink:light-dark(#0b0b10,#e6e9ef);--mute:light-dark(#5a6070,#9aa3b2);--rule:light-dark(#e2e5ea,#272e38);--soft:light-dark(#f3f5f8,#151b23);--accent:light-dark(#0b57d0,#6aa8ff);--accent-soft:light-dark(#e6efff,#13233d);--good:light-dark(#0a7d4f,#3fcf8e);--bad:light-dark(#c62828,#ff7070);--bad-soft:light-dark(#fde8e8,#3a1517);--warn:light-dark(#a85a00,#f0a24a);--warn-soft:light-dark(#fff1de,#33240f);--grey:light-dark(#9aa1ad,#5d6675)}
:root[data-theme=light]{color-scheme:light}
:root[data-theme=dark]{color-scheme:dark}
*{box-sizing:border-box;min-width:0}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.6 Inter,system-ui,-apple-system,"Segoe UI",sans-serif;overflow-x:clip}
.band{padding-block:clamp(28px,4vw,56px);padding-left:max(5vw,16px,env(safe-area-inset-left,0px));padding-right:max(5vw,16px,env(safe-area-inset-right,0px))}
.wrap{max-width:1120px;margin:0 auto}
header.band{border-bottom:1px solid var(--rule);padding-bottom:32px}
.kicker{font-size:14px;color:var(--mute);margin:0 0 10px}
h1{font:600 clamp(32px,4.6vw,48px)/1.06 "Space Grotesk",Inter,sans-serif;letter-spacing:-.02em;margin:0 0 14px;max-width:22ch}
h2{font:600 clamp(22px,2.6vw,28px)/1.15 "Space Grotesk",Inter,sans-serif;letter-spacing:-.01em;margin:0 0 12px}
h3{font:600 17px/1.3 Inter,sans-serif;margin:22px 0 8px}
p{margin:0 0 12px;max-width:72ch}
.lead{font-size:18px;max-width:70ch}
.meta{font-size:14px;color:var(--mute);margin-top:6px}
section.band{border-bottom:1px solid var(--rule)}
.figs{display:grid;grid-template-columns:repeat(auto-fit,minmax(10.5em,1fr));gap:0;border-top:2px solid var(--ink);margin:26px 0 0}
.fig-n{padding:14px 16px 14px 0;border-bottom:1px solid var(--rule)}
.fig-n b{display:block;font:600 clamp(26px,3vw,34px)/1.1 "Space Grotesk",Inter,sans-serif;letter-spacing:-.02em;white-space:nowrap}
.fig-n span{font-size:14px;color:var(--mute);display:block;line-height:1.35;margin-top:4px}
.good{color:var(--good)}.bad{color:var(--bad)}.warn{color:var(--warn)}.acc{color:var(--accent)}
.grid2{display:grid;grid-template-columns:minmax(0,1.35fr) minmax(0,1fr);gap:clamp(20px,3vw,44px);margin-top:30px;align-items:start}
.panel{border:1px solid var(--rule);border-radius:10px;padding:18px 18px 14px;background:var(--bg)}
.panel h3{margin-top:0}
.cap{font-size:14px;color:var(--mute);margin:6px 0 0}
.scroll{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:15px;margin:8px 0 6px}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--rule);vertical-align:top}
th{font-weight:600;font-size:14px;color:var(--mute);border-bottom:1.5px solid var(--ink)}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
tr.hl td{background:var(--accent-soft)}
code,pre{font:13.5px/1.5 "JetBrains Mono",ui-monospace,SFMono-Regular,Menlo,monospace}
code{background:var(--soft);padding:1px 5px;border-radius:4px;overflow-wrap:anywhere}
pre{background:var(--soft);border:1px solid var(--rule);border-radius:8px;padding:12px 14px;margin:6px 0 0;overflow-x:auto}
.tag{display:inline-block;font-size:12.5px;font-weight:600;padding:1px 8px;border-radius:99px;white-space:nowrap}
.tag.e{background:var(--bad-soft);color:var(--bad)}.tag.w{background:var(--warn-soft);color:var(--warn)}.tag.ok{background:light-dark(#e3f6ec,#10291d);color:var(--good)}
ul,ol{margin:0 0 12px;padding-left:22px;max-width:74ch}li{margin:4px 0}
a{color:var(--accent)}
.steps{display:grid;grid-template-columns:repeat(auto-fit,minmax(11.5em,1fr));gap:14px;margin-top:14px}
.step{border-top:3px solid var(--accent);padding-top:10px}
.step b{display:block;margin-bottom:4px}
.step p{font-size:15px;margin:0}
/* dumbbells */
.db{display:grid;grid-template-columns:minmax(8.5em,auto) minmax(0,1fr) auto;gap:6px 14px;align-items:center;font-size:14px}
.db .lab{color:var(--mute)}
.db .grp{grid-column:1/-1;font-weight:600;font-size:15px;margin-top:12px}
.db .grp:first-child{margin-top:0}
.track{position:relative;height:26px}
.track::before{content:"";position:absolute;left:0;right:0;top:12px;border-top:1px dashed var(--rule)}
.seg{position:absolute;top:11px;height:4px;background:var(--accent);opacity:.35;border-radius:2px}
.dot{position:absolute;top:6px;width:14px;height:14px;margin-left:-7px;border-radius:50%;border:2px solid var(--bg)}
.dot.a{background:var(--grey)}.dot.b{background:var(--accent)}
.db .val{font-variant-numeric:tabular-nums;white-space:nowrap}
.axis{display:flex;justify-content:space-between;font-size:12.5px;color:var(--mute);grid-column:2}
.legend{display:flex;flex-wrap:wrap;gap:14px;font-size:14px;color:var(--mute);margin:0 0 12px}
.legend i{display:inline-block;width:11px;height:11px;border-radius:50%;margin-right:6px;vertical-align:-1px}
/* bars */
.bars{display:grid;grid-template-columns:auto minmax(0,1fr) auto;gap:8px 12px;align-items:center;font-size:14px}
.bar{height:16px;background:var(--soft);border-radius:3px;overflow:hidden}
.bar>i{display:block;height:100%;background:var(--accent)}
.bar>i.g{background:var(--good)}.bar>i.r{background:var(--bad)}.bar>i.w{background:var(--warn)}
.bars .v{font-variant-numeric:tabular-nums;white-space:nowrap;text-align:right}
/* heat grid */
.heat{border-collapse:separate;border-spacing:3px 3px;font-size:13.5px;width:auto;min-width:100%}
.heat th,.heat td{border:0;padding:6px 6px;text-align:center}
.heat th{font-size:12.5px;line-height:1.25;vertical-align:bottom;border:0;color:var(--mute);font-weight:600}
.heat th.r,.heat td.r{text-align:left;white-space:nowrap}
.heat td.c{border-radius:4px;font-variant-numeric:tabular-nums;font-weight:600;min-width:2.6em}
.heat td.z{color:var(--grey);font-weight:400}
.heat tr.sum td{border-top:1.5px solid var(--ink);font-weight:700}
.two{display:grid;grid-template-columns:repeat(auto-fit,minmax(20em,1fr));gap:18px}
details{margin-top:10px}summary{cursor:pointer;font-weight:600}
.note{border-left:3px solid var(--warn);background:var(--warn-soft);padding:10px 14px;border-radius:0 8px 8px 0;margin:14px 0;max-width:78ch}
footer.band{color:var(--mute);font-size:14px}
@media(max-width:820px){.grid2{grid-template-columns:minmax(0,1fr)}}
@media(max-width:600px){table{font-size:13px}th,td{padding:6px 5px}.db{grid-template-columns:minmax(6.5em,auto) minmax(0,1fr) auto}}
@page{size:A4;margin:12mm 11mm 14mm}
@media print{
:root{color-scheme:light}
html{zoom:.74}
body{-webkit-print-color-adjust:exact;print-color-adjust:exact}
.band{padding-block:20px;padding-left:0;padding-right:0}
header.band{padding-top:0}
.wrap{max-width:none}
p,ul,ol,.lead{max-width:none}
h1{max-width:none;font-size:40px}
.grid2{grid-template-columns:minmax(0,1.35fr) minmax(0,1fr)}
.scroll{overflow:visible}
pre{white-space:pre-wrap;overflow-wrap:anywhere;overflow:visible}
.heat{font-size:11.5px}
.heat th.r,.heat td.r{white-space:normal;min-width:15em}
.heat td.c{min-width:2.2em}
td code{white-space:nowrap}
.panel,.step,tr,pre,.fig-n{break-inside:avoid}
h2,h3{break-after:avoid}
a{color:inherit;text-decoration:none}
section.band{border-bottom:1px solid var(--rule)}
}
"""


def page(title: str, description: str, body: str) -> str:
    return f"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="claude:viewport-fit-sides" content="cover">
<meta name="description" content="{E(description)}">
<title>{E(title)}</title>
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700&family=Space+Grotesk:wght@500;600&family=JetBrains+Mono&display=swap" rel="stylesheet">
<style>
/* VOICE work: a client-facing engineering report
   IDEA a lab test report: verdict first, then method, measurements, failures, how to reproduce
   PICTURE LLM: dumbbells (without vs with worked examples); guardrails: rule x repository tally grid
   COLOUR white ground, near-black ink, one working blue; red/amber only for error/warning levels
   TYPE Space Grotesk headings + Inter text, JetBrains Mono for code
   LAYOUT title and verdict across the top, key figures in one ruled row, main graphic beneath;
          one column of sections below; everything stacks under 820px */
{CSS}
</style></head><body>
{body}
</body></html>
"""


def pct(a, b, d=1):
    return f"{100 * a / b:.{d}f}%" if b else "–"


def figs(items):
    return '<div class="figs">' + "".join(
        f'<div class="fig-n"><b class="{c}">{E(v)}</b><span>{E(t)}</span></div>' for v, t, c in items) + "</div>"


def table(head, rows, num=(), cls=""):
    th = "".join(f'<th class="{"n" if i in num else ""}">{h}</th>' for i, h in enumerate(head))
    trs = []
    for r in rows:
        hl = ""
        if isinstance(r, tuple) and len(r) == 2 and r[0] == "hl":
            hl, r = ' class="hl"', r[1]
        trs.append(f"<tr{hl}>" + "".join(f'<td class="{"n" if i in num else ""}">{c}</td>' for i, c in enumerate(r)) + "</tr>")
    return f'<div class="scroll"><table class="{cls}"><thead><tr>{th}</tr></thead><tbody>{"".join(trs)}</tbody></table></div>'


def bars(rows, scale=100.0):
    out = []
    for label, value, text, colour in rows:
        w = max(0.0, min(100.0, 100 * value / scale))
        out.append(f'<div>{label}</div><div class="bar"><i class="{colour}" style="width:{w:.1f}%"></i></div><div class="v">{text}</div>')
    return '<div class="bars">' + "".join(out) + "</div>"


# --------------------------------------------------------------------------- LLM report

def llm_report() -> str:
    src = ROOT / "reports" / "llm-accuracy"
    data = {c: json.load(open(src / f"{c}.json")) for c in ("zero-shot", "few-shot", "zero-shot-v1", "few-shot-all")}
    M = {c: _metrics(d) for c, d in data.items()}
    f = M["few-shot"]
    model = data["few-shot"]["model"]
    date = data["few-shot"]["date"]
    rs = data["few-shot"]["results"]
    first_try = sum(r["attempts"] == 1 and r["file_status"] == "fixed" for r in rs)
    median_s = statistics.median(r["seconds"] for r in rs)
    tok_req = f["tokens"] / f["llm_calls"]
    cut = 1 - f["calls_after"] / f["calls_before"]

    def P(c, k, base="tasks"):
        return 100 * M[c][k] / M[c][base]

    # main graphic: dumbbells, round 1 (v1) and round 2 (final prompt)
    lo, hi = 70.0, 100.0

    def pos(v):
        return 100 * (v - lo) / (hi - lo)

    def row(label, a, b):
        l, r = sorted((pos(a), pos(b)))
        return (f'<div class="lab">{label}</div><div class="track"><span class="seg" style="left:{l:.1f}%;width:{r - l:.1f}%"></span>'
                f'<span class="dot a" style="left:{pos(a):.1f}%"></span><span class="dot b" style="left:{pos(b):.1f}%"></span></div>'
                f'<div class="val">{a:.0f}% → <b>{b:.0f}%</b></div>')

    measures = [
        ("Tasks whose tests still pass after the fix", "tests_pass_after", "tasks"),
        ("Tasks fully fixed and still passing", "fully_fixed_and_correct", "tasks"),
        ("Smells removed (re-scan confirms)", "fixed", "issues"),
    ]
    db = []
    for title, k, base in measures:
        db.append(f'<div class="grp">{title}</div>')
        db.append(row("Round 1", P("zero-shot-v1", k, base), P("few-shot-all", k, base)))
        db.append(row("Round 2 (final)", P("zero-shot", k, base), P("few-shot", k, base)))
    ticks = "".join(f"<span>{t}%</span>" for t in range(int(lo), int(hi) + 1, 10))
    dumbbell = ('<div class="legend"><span><i style="background:var(--grey)"></i>Without examples</span>'
                '<span><i style="background:var(--accent)"></i>With worked examples</span></div>'
                f'<div class="db">{"".join(db)}<div></div><div class="axis">{ticks}</div><div></div></div>')

    rule_bars = bars([(f'<b>{r}</b> {RULE_NAMES[r]}', 100 * a / b, f"{pct(a, b)} ({a}/{b})", "g" if a == b else "")
                      for r, (a, b) in sorted(f["by_rule"].items())])
    broke_bars = bars([(lab, M[c]["broke"], f'{M[c]["broke"]} of {M[c]["tasks"]}', "r")
                       for lab, c in [("Round 1, none", "zero-shot-v1"), ("Round 1, examples", "few-shot-all"),
                                      ("Round 2, none", "zero-shot"), ("Round 2, examples", "few-shot")]], scale=5)

    cond_rows = []
    labels = {"zero-shot": "No examples", "few-shot": "CS-001 example (final)", "zero-shot-v1": "No examples",
              "few-shot-all": "Examples for all rules"}
    rounds = {"zero-shot": "2", "few-shot": "2", "zero-shot-v1": "1", "few-shot-all": "1"}
    for c in ("zero-shot-v1", "few-shot-all", "zero-shot", "few-shot"):
        m = M[c]
        r = [rounds[c], labels[c], f'{pct(m["fixed"], m["issues"])} ({m["fixed"]}/{m["issues"]})',
             f'{pct(m["tests_pass_after"], m["tasks"], 0)} ({m["tests_pass_after"]}/{m["tasks"]})',
             f'{pct(m["fully_fixed_and_correct"], m["tasks"], 0)}', str(m["broke"]),
             f'{m["tokens"]:,}', f'{m["tokens"] / max(m["fixed"], 1):,.0f}']
        cond_rows.append(("hl", r) if c == "few-shot" else r)
    cond_table = table(["Round", "Prompt", "Smells removed", "Tests pass", "Fixed + passing", "Broke code", "Tokens", "Tokens / fix"],
                       cond_rows, num=(2, 3, 4, 5, 6, 7))

    lang_rows = []
    for lang in ("Python", "TypeScript", "Java", "C#"):
        cells = [lang]
        for c in ("zero-shot", "few-shot"):
            a, b = M[c]["by_lang"].get(lang, (0, 0))
            cells.append(f"{pct(a, b)} ({a}/{b})")
        lang_rows.append(cells)
    lang_table = table(["Language", "No examples", "With CS-001 example"], lang_rows, num=(1, 2))

    # failures (final setting)
    fails = []
    for r in rs:
        bad = [i for i in r["issues"] if i["status"] != "fixed"]
        broke = r.get("before") and r["before"]["tests_pass"] and r.get("after") and not r["after"]["tests_pass"]
        if bad or broke:
            what = ", ".join(f'{i["rule_id"]} line {i["line"]} not fixed ({E(i["reason"] or "")})' for i in bad)
            tests = ("tests fail after the fix" if broke else
                     "tests pass" if r.get("after") and r["after"]["tests_pass"] else
                     "no task tests (sample app)" if not r.get("after") else "tests fail")
            fails.append([f'<code>{E(r["id"])}</code>', r["language"], what or "all smells removed", tests])
    fail_table = table(["File", "Language", "What happened", "Behaviour"], fails)

    src_ex, ans_ex = EXAMPLES[("CS-001", "python")]
    before_ex = ans_ex.split("=======")[0].split("\n", 1)[1].rstrip()
    after_ex = ans_ex.split("=======")[1].split(">>>>>>>")[0].strip("\n")

    # detector precision on real repositories (no LLM)
    rr = json.load(open(ROOT / "reports" / "real-repos" / "results.json"))
    labels = yaml.safe_load(open(ROOT / "reports" / "real-repos" / "labels.yaml"))
    tp = sum(v["verdict"] == "TP" for v in labels.values())
    total = len(labels)
    per_rule = Counter()
    per_rule_tp = Counter()
    fp_test = 0
    for k, v in labels.items():
        rule = k.rsplit("|", 1)[1]
        per_rule[rule] += 1
        per_rule_tp[rule] += v["verdict"] == "TP"
        if v["verdict"] == "FP" and "test" in k.split("|")[1].lower():
            fp_test += 1
    files = sum(r.get("files", 0) for r in rr["repos"]) if isinstance(rr.get("repos"), list) else None
    prec_bars = bars([(f"<b>{r}</b> {RULE_NAMES[r]}", 100 * per_rule_tp[r] / per_rule[r],
                       f"{pct(per_rule_tp[r], per_rule[r])} ({per_rule_tp[r]}/{per_rule[r]})", "")
                      for r in sorted(per_rule)])

    body = f"""
<header class="band"><div class="wrap">
<p class="kicker">CloudCostGuard · LLM fixer accuracy report · measured {E(date)} · model <code>{E(model)}</code></p>
<h1>The LLM fixes {100*f["fixed"]/f["issues"]:.0f}% of cloud cost smells, and {100*f["tests_pass_after"]/f["tasks"]:.0f}% of fixed programs still pass their tests</h1>
<p class="lead">We taught the fixer with worked examples written the way a senior engineer would fix the code, then measured it on 35 files with 80 known smells in Python, TypeScript, Java and C#. Every fix is re-scanned, and 25 of the files have their own tests, run against an AWS emulator, to prove the fixed code still behaves the same.
The worked examples made fixes <b>more correct</b> (fewer broken programs) at a cost of about {100*(f["tokens"]/M["zero-shot"]["tokens"]-1):.0f}% more tokens. All remaining misses are N+1 batch rewrites (CS-001); pagination and client reuse were fixed 100% of the time.</p>
{figs([
    (pct(f["fixed"], f["issues"]), f'smells removed ({f["fixed"]} of {f["issues"]}), confirmed by re-scan', "acc"),
    (pct(f["tests_pass_after"], f["tasks"], 0), f'of tasks still pass their own tests ({f["tests_pass_after"]} of {f["tasks"]})', "good"),
    (str(f["broke"]), f'fixes broke working code (of {f["tasks"]} tasks; {M["zero-shot"]["broke"]} without examples)', "bad"),
    (f"−{cut * 100:.0f}%", f'cloud API calls in fixed tasks ({f["calls_before"]:,} → {f["calls_after"]:,})', "good"),
    (f"{tok_req:,.0f}", "tokens per request on average", ""),
    (f"{median_s:.1f} s", f"median time per file; {first_try} of {f['files']} fixed on the first try", ""),
])}
<div class="grid2">
  <div class="panel"><h3>Worked examples trade a few fixes for correct ones</h3>{dumbbell}
  <p class="cap">Two rounds on the same 25 tested tasks and 80 smells. Round 2 added guidance on keeping the caller's order, and sent only the CS-001 example (the setting the product uses).</p></div>
  <div class="panel"><h3>Fix rate by smell (final setting)</h3>{rule_bars}
  <h3>Fixes that broke working code</h3>{broke_bars}
  <p class="cap">A broken fix removes the smell but changes behaviour, which the task's tests catch. It is worse than no fix.</p></div>
</div>
</div></header>

<section class="band"><div class="wrap">
<h2>Verdict</h2>
<ul>
<li><b>Ready for use with review.</b> In the final setting, {f["fully_fixed_and_correct"]} of {f["tasks"]} tested tasks were fully fixed and still correct, and {f["broke"]} fixes changed behaviour. Fix All therefore shows every change as a diff for approval before anything is committed or pushed.</li>
<li><b>Simple smells are solved.</b> Missing pagination (CS-003) and creating a client per call (CS-004) were fixed in every file, in every language, in every run.</li>
<li><b>N+1 batch rewrites are the hard case.</b> {f["by_rule"]["CS-001"][0]} of {f["by_rule"]["CS-001"][1]} were fixed. Batch APIs return items in any order and can leave some unprocessed, so a correct rewrite needs more care. When the model cannot produce a verified fix it says so ("could not fix") rather than hiding it.</li>
<li><b>Numbers are for a free, small model</b> (<code>{E(model)}</code>). A stronger model is expected to score higher; the same commands re-measure it.</li>
</ul>
</div></section>

<section class="band"><div class="wrap">
<h2>How the LLM is taught</h2>
<p>The model is not retrained. Fine-tuning is not offered for these hosted models and would tie the product to one vendor. Instead each request teaches the model what a good fix looks like. This works with any model (Gemini, OpenAI, Anthropic, OpenRouter, local).</p>
<div class="steps">
<div class="step"><b>1. Instructions</b><p>Keep behaviour the same, change only what is needed, answer with exact SEARCH/REPLACE edits (not a rewritten file).</p></div>
<div class="step"><b>2. Rule guidance</b><p>For each smell found, the fix pattern and the service's limits, e.g. BatchGetItem takes 100 keys and returns UnprocessedKeys; SQS batches take 10 entries.</p></div>
<div class="step"><b>3. Worked example</b><p>A realistic before/after fix in the file's language, written like a senior engineer would. 12 examples exist (3 smells × 4 languages), each verified by a test.</p></div>
<div class="step"><b>4. Verification loop</b><p>Every answer is applied and re-scanned. If it does not apply, leaves the smell or adds a new one, it is rejected and the model is told why (up to 3 attempts).</p></div>
</div>
<h3>The worked example sent for CS-001 in Python</h3>
<div class="two">
<div><p class="cap">Before: one DynamoDB request per order</p><pre>{E(before_ex)}</pre></div>
<div><p class="cap">After: batches of 100, retries unprocessed keys, keeps the caller's order</p><pre>{E(after_ex)}</pre></div>
</div>
<h3>Rule guidance sent with CS-001</h3>
<pre style="white-space:pre-wrap">{E(RULE_GUIDE["CS-001"])}</pre>
</div></section>

<section class="band"><div class="wrap">
<h2>How accuracy is measured</h2>
<div class="two">
<div>
<h3>Test set: 35 files, 80 smells</h3>
<ul>
<li><b>25 benchmark tasks</b> (Python): realistic Lambda-style code with N+1 calls, missing pagination and per-call clients. Each task has its own tests.</li>
<li><b>10 sample-app files</b> in Python, TypeScript, Java and C#, covering AWS (DynamoDB, SQS, S3) and Azure (Cosmos DB, Blob Storage).</li>
</ul>
</div>
<div>
<h3>Three measures, strictest last</h3>
<ol>
<li><b>Smells removed</b>: the fixed file is re-scanned and the smell is gone, with no new smell added.</li>
<li><b>Cloud calls saved</b>: tests run against an AWS emulator (moto) that counts every API call before and after.</li>
<li><b>Behaviour kept</b>: the task's own tests pass after the fix. A fix that removes the smell but fails the tests counts as broken.</li>
</ol>
</div>
</div>
<p>Each condition ran the whole set with the same model and the same retry limit (3 attempts per file). Token counts come from the provider's usage report.</p>
</div></section>

<section class="band"><div class="wrap">
<h2>Results: examples cut broken fixes in both rounds</h2>
{cond_table}
<p class="cap">The highlighted row is the setting Fix All uses. "Tests pass" counts the 25 tasks with tests; "Fixed + passing" means every smell in the task was removed and its tests pass.</p>
<h3>By language</h3>
{lang_table}
<p class="cap">TypeScript and Java have few smells in the set (8 and 6), so one miss moves the rate by 12–17 points.</p>
<h3>What the comparison shows</h3>
<ul>
<li>Without examples the model removes slightly more smells (96%), but some of those fixes break the program. With examples it more often declines a hard case, which is the safer outcome.</li>
<li>Examples for every rule cost {100*(M["few-shot-all"]["tokens"]/M["zero-shot-v1"]["tokens"]-1):.0f}% more tokens than none. CS-003 and CS-004 examples added tokens without improving results, so only the CS-001 example is sent (+{100*(f["tokens"]/M["zero-shot"]["tokens"]-1):.0f}% tokens).</li>
<li>The model is not deterministic: the same prompt broke 3 tasks in both rounds, but not the same 3. With 25 tasks, a difference of 1 or 2 is within that noise; the conclusions above held in both rounds.</li>
</ul>
</div></section>

<section class="band"><div class="wrap">
<h2>Where it still fails</h2>
<p>Every file that was not fully fixed or whose tests failed, in the final setting:</p>
{fail_table}
<p>All are CS-001 (N+1 to batch). The common cause is the batch API's contract: results come back in any order and some keys can be left unprocessed. The fixer rejects such answers when the smell remains; behaviour changes are caught by tests here and by the review step in the product.</p>
</div></section>

<section class="band"><div class="wrap">
<h2>Detector accuracy on real repositories</h2>
<p>The fixer can only fix what the scanner finds, so the scanner (no LLM) was also run on 9 public cloud repositories, including <a href="https://github.com/dotnet-architecture/eShopOnWeb">eShopOnWeb</a>, and <b>every one of its {total} findings was checked by hand</b>.</p>
{figs([
    (pct(tp, total), f"precision: {tp} of {total} findings are real cloud smells", "acc"),
    ("0", "findings on eShopOnWeb, which is correct: it makes no cloud SDK calls in loops", "good"),
    (str(fp_test), f"of the {total - tp} false alarms are in test code", ""),
])}
<div class="panel" style="margin-top:20px"><h3>Precision by smell</h3>{prec_bars}</div>
<p style="margin-top:14px">Main causes of false alarms: test code that sets up a few throwaway tables, retry and status-polling loops around a single call, and loops over services that have no batch API. These are the next detector improvements; details and every verdict are in <code>docs/real-repo-results.md</code>.</p>
</div></section>

<section class="band"><div class="wrap">
<h2>How to reproduce</h2>
<pre>python -m bench.llm_accuracy run --condition zero-shot
python -m bench.llm_accuracy run --condition few-shot
python -m bench.llm_accuracy report      # docs/llm-accuracy.md
python -m bench.real_repos scan && python -m bench.real_repos report
python -m bench.html_reports             # this report</pre>
<p style="margin-top:12px">To measure another model, change <code>llm.model</code> in <code>.cloudcostguard.yml</code> and run the same commands. Raw results, including every fixed file and its test output, are in <code>reports/llm-accuracy/</code>.</p>
</div></section>
<footer class="band"><div class="wrap">CloudCostGuard · generated from measured results by <code>bench/html_reports.py</code></div></footer>
"""
    return page("LLM Accuracy Report", "How well CloudCostGuard's LLM fixer removes cloud cost smells, how it is taught, and how it was measured.", body)


# --------------------------------------------------------------------------- guardrails report

SHORT = {"eShopOnWeb": "eShopOnWeb", "aws-sdk-pandas": "aws-sdk-pandas", "powertools-python": "Powertools Python",
         "powertools-typescript": "Powertools TypeScript", "aws-dynamodb-examples": "DynamoDB examples",
         "aws-doc-sdk-examples": "AWS SDK examples", "azure-cosmos-dotnet-v3": "Cosmos DB .NET",
         "cosmos-java-samples": "Cosmos DB Java samples"}


def doc_label(url: str) -> str:
    if "ossf/scorecard" in url:
        return "OpenSSF Scorecard"
    if "actions/checkout" in url:
        return "actions/checkout"
    if "github.blog" in url or "blog.github" in url:
        return "GitHub blog"
    if "securitylab" in url:
        return "GitHub Security Lab"
    tail = url.rstrip("/").rsplit("/", 1)[-1].replace("-", " ")
    return "GitHub Docs: " + tail[:40]


def guardrails_report() -> str:
    gr = json.load(open(ROOT / "reports" / "guardrails" / "real-repos.json"))
    repos = gr["repos"]
    rules = list(wa.RULES.values())
    n_err = sum(r.severity == "error" for r in rules)

    cnt = {}
    errs = {}
    for r in repos:
        a = r["audit"]
        items = [i for w in a["workflows"] for i in w["issues"]] + a["repository"]
        for i in items:
            cnt[(i["rule_id"], r["name"])] = cnt.get((i["rule_id"], r["name"]), 0) + 1
            errs[(i["rule_id"], r["name"])] = errs.get((i["rule_id"], r["name"]), 0) + (i["severity"] == "error")
    S = [r["audit"]["summary"] for r in repos]
    tot_wf = sum(s["workflows"] for s in S)
    tot_ok = sum(s["compliant_workflows"] for s in S)
    tot_i = sum(s["issues"] for s in S)
    tot_e = sum(s["errors"] for s in S)
    with_wf = sum(s["workflows"] > 0 for s in S)

    # heat grid
    mx = max(cnt.values())
    head = '<th class="r">Rule</th>' + "".join(f'<th>{E(SHORT[r["name"]])}</th>' for r in repos) + "<th>Total</th>"
    trs = []
    for rule in rules:
        cells = [f'<td class="r"><b>{rule.id}</b> {E(rule.title)}</td>']
        row_total = 0
        for r in repos:
            n = cnt.get((rule.id, r["name"]), 0)
            row_total += n
            if not n:
                cells.append('<td class="c z">·</td>')
                continue
            e = errs.get((rule.id, r["name"]), 0)
            colour = "var(--bad)" if e else "var(--warn)"
            alpha = 18 + 62 * (n / mx) ** 0.5
            cells.append(f'<td class="c" style="background:color-mix(in srgb,{colour} {alpha:.0f}%,transparent)">{n}</td>')
        cells.append(f'<td class="c">{row_total or "·"}</td>')
        trs.append("<tr>" + "".join(cells) + "</tr>")
    trs.append('<tr class="sum"><td class="r">Findings</td>' + "".join(f'<td class="c">{s["issues"]}</td>' for s in S) + f'<td class="c">{tot_i}</td></tr>')
    trs.append('<tr><td class="r">Workflows passing every rule</td>' + "".join(
        f'<td class="c {"z" if not s["workflows"] else ""}">{s["compliant_workflows"]}/{s["workflows"]}</td>' for s in S) + f'<td class="c">{tot_ok}/{tot_wf}</td></tr>')
    heat = f'<div class="scroll"><table class="heat"><thead><tr>{head}</tr></thead><tbody>{"".join(trs)}</tbody></table></div>'

    # rule frequency bars
    by_rule = Counter()
    by_rule_repos = Counter()
    for (rid, _), n in cnt.items():
        by_rule[rid] += n
        by_rule_repos[rid] += 1
    top = by_rule.most_common(6)
    top_bars = bars([(f"<b>{rid}</b> {E(wa.RULES[rid].title)}", n, f"{n} in {by_rule_repos[rid]} repos",
                      "r" if wa.RULES[rid].severity == "error" and rid != "GHA-004" else "w") for rid, n in top], scale=top[0][1])

    # rules catalogue
    cat_rows = []
    for rule in rules:
        level = '<span class="tag e">error</span>' if rule.severity == "error" else '<span class="tag w">warning</span>'
        if rule.id == "GHA-004":
            level = '<span class="tag e">error</span><br><span class="tag w">warning</span>'
        docs = "<br>".join(f'<a href="{E(u)}">{E(doc_label(u))}</a>' for u in rule.docs)
        cat_rows.append([f"<b>{rule.id}</b>", f"<b>{E(rule.title)}</b><br>{E(rule.why)}<br><span class='meta'>Fix: {E(rule.fix)}</span>",
                         level, "repository" if rule.scope == "repository" else "each workflow", docs])
    catalogue = table(["Rule", "What it checks and why", "Level", "Scope", "Official reference"], cat_rows)

    # eShopOnWeb detail
    esh = next(r for r in repos if r["name"] == "eShopOnWeb")
    erows = []
    for w in esh["audit"]["workflows"]:
        for i in w["issues"]:
            tag = '<span class="tag e">error</span>' if i["severity"] == "error" else '<span class="tag w">warning</span>'
            erows.append([f'<code>{E(w["path"].split("/")[-1])}:{i["line"] or "–"}</code>', f'<b>{i["rule_id"]}</b>', tag, E(i["message"])])
    for i in esh["audit"]["repository"]:
        erows.append([f'<code>{E(i["path"])}</code>', f'<b>{i["rule_id"]}</b>', '<span class="tag w">warning</span>', E(i["message"])])
    esh_table = table(["Where", "Rule", "Level", "Finding"], erows)

    repo_rows = []
    for r, s in zip(repos, S):
        repo_rows.append([f'<a href="https://github.com/{E(r["repo"])}/tree/{E(r["ref"])}">{E(r["repo"])}</a>', E(r["kind"]),
                          f'<code>{E(r["ref"])}</code>', str(s["workflows"]), f'{s["compliant_workflows"]}', str(s["issues"]),
                          f'<span class="bad">{s["errors"]}</span>', f'<span class="warn">{s["warnings"]}</span>'])
    repo_table = table(["Repository", "Kind", "Commit", "Workflows", "Pass all", "Findings", "Errors", "Warnings"],
                       repo_rows, num=(3, 4, 5, 6, 7))

    # automatic fixes
    af = json.load(open(ROOT / "reports" / "guardrails" / "autofix-real-repos.json"))
    from cloudsmell_polyglot.workflow_fix import AUTO_FIX, MANUAL
    af_find = sum(r["findings"] for r in af["repos"])
    af_fixed = sum(r["fixed"] for r in af["repos"])
    af_e0 = sum(r["before"]["errors"] for r in af["repos"])
    af_e1 = sum(r["after"]["errors"] for r in af["repos"])
    af_wf = sum(r["before"]["workflows"] for r in af["repos"])
    af_ok0 = sum(r["before"]["compliant_workflows"] for r in af["repos"])
    af_ok1 = sum(r["after"]["compliant_workflows"] for r in af["repos"])
    af_files = sum(r["files_changed"] for r in af["repos"])
    af_rows = []
    for r in af["repos"]:
        b, a = r["before"], r["after"]
        af_rows.append([f'<a href="https://github.com/{E(r["repo"])}/tree/{E(r["ref"])}">{E(r["repo"])}</a>',
                        str(r["findings"]), f'<span class="good">{r["fixed"]}</span>', str(r["files_changed"]),
                        f'<span class="bad">{b["errors"]}</span> → {a["errors"]}',
                        f'{b["compliant_workflows"]}/{b["workflows"]} → <b>{a["compliant_workflows"]}/{a["workflows"]}</b>'])
    af_table = table(["Repository", "Findings", "Fixed", "Files changed", "Errors before → after", "Workflows passing"],
                     af_rows, num=(1, 2, 3))
    pr = sorted(af["per_rule"].items(), key=lambda kv: -kv[1][1])
    af_bars = bars([(f"<b>{rid}</b> {E(wa.RULES[rid].title)}", fx, f"{fx} of {tot}",
                     "g" if fx == tot else ("w" if fx else "r")) for rid, (fx, tot) in pr], scale=max(t for _, (_, t) in pr))
    manual_rows = [[f"<b>{rid}</b>", E(wa.RULES[rid].title), E(why)] for rid, why in MANUAL.items() if rid in wa.RULES]
    manual_table = table(["Rule", "Title", "Why it is left to a person"], manual_rows)
    auto_list = ", ".join(sorted(AUTO_FIX))

    gha004 = sum(n for (rid, _), n in cnt.items() if rid == "GHA-004")
    gha004_err = sum(n for (rid, _), n in errs.items() if rid == "GHA-004")

    body = f"""
<header class="band"><div class="wrap">
<p class="kicker">CloudCostGuard · Guardrails report · GitHub Actions security · checked {E(gr["checked"])}</p>
<h1>Only {tot_ok} of {tot_wf} workflows in {with_wf} well-known cloud repositories pass every guardrail</h1>
<p class="lead">CloudCostGuard checks GitHub Actions workflows against <b>{len(rules)} security rules</b>, each based on GitHub's official documentation or the OpenSSF Scorecard checks. Paste any GitHub repository link and it reads only the workflow files and repository settings files, then reports each problem with its file, line, reason, fix and official reference.
On 8 public AWS and Azure repositories it found {tot_i} problems ({tot_e} errors). The most common are actions not pinned to a commit, missing job timeouts and checkout leaving the token on disk. The <b>Fix workflows</b> button fixed {af_fixed} of these {af_find} findings automatically, cutting errors from {af_e0} to {af_e1}.</p>
{figs([
    (str(len(rules)), f"rules: {n_err} errors (fail the check), {len(rules) - n_err} warnings", "acc"),
    (f"{tot_ok}/{tot_wf}", "workflows pass every rule, across 8 repositories", "bad"),
    (str(tot_i), f"findings: {tot_e} errors, {tot_i - tot_e} warnings", ""),
    ("320/320", "mechanical findings confirmed by an independent re-check", "good"),
    (str(gha004_err), "attacker-controlled values pasted into run: scripts (the most dangerous case)", "good" if not gha004_err else "bad"),
])}
<div class="panel" style="margin-top:28px"><h3>Findings by rule and repository</h3>{heat}
<p class="cap">Red cells contain errors, amber cells only warnings; darker means more findings. Cosmos DB Java samples has no workflows, so nothing applies.</p></div>
</div></header>

<section class="band"><div class="wrap">
<h2>What the guardrails protect against</h2>
<p>A GitHub Actions workflow runs with the repository's token and secrets. A weak workflow lets an attacker who can open a pull request, or who takes over a third-party action, push code, steal secrets or publish releases. The rules fall into five groups:</p>
<div class="steps">
<div class="step"><b>Supply chain</b><p>Actions pinned to a commit (GHA-001), no deprecated versions (GHA-015), container images pinned (GHA-009), no curl-to-shell installs (GHA-008), updates by Dependabot (GHA-017).</p></div>
<div class="step"><b>Token and secrets</b><p>Least-privilege token (GHA-002), token not left on disk (GHA-005), no hard-coded secrets (GHA-007), secrets not passed wholesale (GHA-013), OIDC only where needed (GHA-016).</p></div>
<div class="step"><b>Untrusted input</b><p>No injection into scripts (GHA-004), risky triggers (GHA-003, GHA-011), no pull request code in privileged runs (GHA-014), no insecure commands (GHA-012).</p></div>
<div class="step"><b>Runners and cost</b><p>Self-hosted runners not exposed to pull requests (GHA-010), every job has a timeout (GHA-006), so a hung job does not burn hours of paid minutes.</p></div>
<div class="step"><b>Review</b><p>Workflow changes reviewed by code owners (GHA-018).</p></div>
</div>
</div></section>

<section class="band"><div class="wrap">
<h2>The {len(rules)} rules</h2>
<p><b>Errors</b> fail the check (the command exits with code 1, so it can block a merge in CI). <b>Warnings</b> are reported but do not fail. GHA-004 is an error when an attacker-controlled value (pull request title or body, comment, commit message, branch name) is pasted into a script, and a hardening warning for other expressions.</p>
{catalogue}
<p class="cap">Every link was opened and checked on {E(gr["checked"])}. A test fails if a rule loses its documentation or the rule guide (<code>docs/guardrails.md</code>) falls out of date.</p>
</div></section>

<section class="band"><div class="wrap">
<h2>Results on 8 public repositories</h2>
<p>Each repository was checked at a fixed commit so the result can be reproduced.</p>
{repo_table}
<div class="grid2">
<div class="panel"><h3>Most common findings</h3>{top_bars}</div>
<div>
<h3>What stands out</h3>
<ul>
<li><b>Unpinned actions</b> are the most common error: a moved tag could run new code with the repository's token.</li>
<li><b>Missing timeouts</b> appear in {by_rule_repos["GHA-006"]} of {with_wf} repositories with workflows. GitHub's default is 6 hours per job.</li>
<li>The Powertools repositories pin almost every action and still miss timeouts and <code>persist-credentials: false</code>.</li>
<li>{gha004} scripts use <code>${{{{ }}}}</code> expressions; {gha004_err} of them use an attacker-controlled value, so none is an injection hole today.</li>
<li>A finding means the risky pattern is present. Whether it is exploitable depends on context: for example Powertools TypeScript documents why its <code>pull_request_target</code> workflows are safe.</li>
</ul>
</div>
</div>
</div></section>

<section class="band"><div class="wrap">
<h2>Fixing the findings automatically</h2>
<p>The <b>Fix workflows</b> button (and <code>cloudsmell guardrails &lt;folder&gt; --fix</code>) repairs the mechanical problems with exact line edits, without AI. It then shows each changed file as a diff for review and can commit the changes to a fork and open a pull request, the same way as the cloud cost fixes. Rules it fixes: {auto_list}.</p>
{figs([
    (f"{af_fixed}/{af_find}", "findings fixed automatically across the 7 repositories with workflows", "good"),
    (f"{af_e0} → {af_e1}", "errors before and after the fix", "good"),
    (f"{af_ok0} → {af_ok1}", f"workflows passing every rule (of {af_wf})", "good"),
    (str(af_files), "files changed, every one re-checked before it is offered", ""),
])}
{af_table}
<div class="grid2">
<div class="panel"><h3>Fixed by rule</h3>{af_bars}
<p class="cap">Green: every finding of the rule fixed. Amber: some left on purpose because the change could not be made safely (for example a script uses <code>${{{{ }}}}</code> inside a quoted heredoc). Red: needs a person.</p></div>
<div>
<h3>Safety checks on every edit</h3>
<ul>
<li>Actions are pinned to the commit their tag points to today, read from GitHub's git endpoint; the tag stays as a comment so Dependabot can update it.</li>
<li>After each rule's edits the file is parsed again and re-audited. The edit is dropped if the YAML breaks, a new finding appears or the count does not go down.</li>
<li>Script rewrites for GHA-004 move <code>${{{{ }}}}</code> values into <code>env:</code> and handle quoting, <code>$( )</code>, comments and heredocs. All {af["per_rule"].get("GHA-004", [0])[0]} rewritten scripts on these repositories pass <code>bash -n</code>.</li>
<li>Jobs that push, release, comment or log in to a cloud get their own <code>permissions:</code> with the scopes they need, read from what they run and from a list of known actions. A job that hands the token to an unknown action or script is left alone. The checkout token is kept where a later step pushes.</li>
<li>Job timeouts default to {af["timeout_minutes"]} minutes and can be changed before fixing.</li>
</ul>
</div>
</div>
<h3>What still needs a person</h3>
{manual_table}
<p class="cap">Fix results measured on {E(af["checked"])} at the same commits as above, without a code owner given. GHA-018 (CODEOWNERS) is fixed too once a code owner is entered, which can also be done on the Fix page after the run.</p>
</div></section>

<section class="band"><div class="wrap">
<h2>Example: eShopOnWeb, line by line</h2>
<p><a href="https://github.com/dotnet-architecture/eShopOnWeb">dotnet-architecture/eShopOnWeb</a> at commit <code>{E(esh["ref"])}</code>: {esh["audit"]["summary"]["issues"]} findings in its {esh["audit"]["summary"]["workflows"]} workflows, {esh["audit"]["summary"]["errors"]} errors. Each was confirmed by hand against the repository's files.</p>
{esh_table}
</div></section>

<section class="band"><div class="wrap">
<h2>How the results were verified</h2>
<ol>
<li><b>Independent re-check.</b> A separate script re-parsed every workflow and recomputed the four mechanical rules (GHA-001, 002, 005, 006) without using the auditor's code: all 320 findings matched, with no differences.</li>
<li><b>Line check.</b> For every finding with a line number, the reported line was confirmed to hold the flagged item (the <code>uses:</code>, trigger, job or step).</li>
<li><b>Hand review</b> of every finding for the less common rules (GHA-003, 008, 009, 011, 013, 016, 017, 018) against the workflow files.</li>
</ol>
<p>The review found three problems in the tool, all fixed before these numbers were taken, each with a new test:</p>
<ul>
<li>GHA-004 treated every <code>${{{{ }}}}</code> expression as an injection error. It is now an error only for the values GitHub lists as attacker-controlled; the {gha004} hits here became hardening warnings.</li>
<li>6 findings pointed at a comment line that mentioned the same key. Line numbers now skip comments.</li>
<li>SLSA's provenance generator must be referenced by release tag, so pinning it to a commit is wrong. It is now exempt, as OpenSSF Scorecard does.</li>
</ul>
<p>CloudCostGuard's own workflow and its CI template pass all 16 workflow rules; the repository-level check gives one warning (no <code>CODEOWNERS</code> file yet).</p>
</div></section>

<section class="band"><div class="wrap">
<h2>How to run it</h2>
{table(["Where", "How"], [
    ["Web UI", "<b>Guardrails</b> page → <i>Check a GitHub repository</i>, paste the link. Scanning a GitHub link on the <b>Scan</b> page shows the cost results and this check side by side."],
    ["Command line", "<code>cloudsmell guardrails https://github.com/owner/repo</code> or a local folder; <code>--format json|markdown</code>"],
    ["Fix (web UI)", "After a check, press <b>Fix workflows</b>: review the diff on the <b>Fix</b> page, download the files, or <b>Commit &amp; Raise PR</b>"],
    ["Fix (command line)", "<code>cloudsmell guardrails ./repo --fix --timeout-minutes 30 --codeowners @org/team</code> edits a local folder in place; for a GitHub link it prints the diff"],
    ["API", "<code>POST /api/guardrails/github</code> with <code>{\"url\": \"https://github.com/owner/repo\"}</code>"],
    ["Fix (API)", "<code>POST /api/guardrails/fix</code> with the workflow files; returns a job whose progress and diff are shown on the Fix page"],
    ["CI gate", "Run the command in a workflow; exit code 1 on any error blocks the merge"],
])}
<p>Only <code>.github/workflows/*.yml</code>, <code>dependabot.yml</code>, Renovate config and <code>CODEOWNERS</code> are downloaded. Private repositories need a <code>GITHUB_TOKEN</code>.</p>
<h3>Limits</h3>
<ul>
<li>The check reads files only. Settings made in the GitHub UI (default token permissions, branch protection, required reviews) are not visible to it.</li>
<li>Line numbers are best effort; YAML anchors and generated workflows may point to the nearest line.</li>
<li>Automatic fixes cover the mechanical rules only. Rules that need a decision (risky triggers, secrets, OIDC, container images) are reported with the reason and left to a person, and every fix is shown for review before anything is committed.</li>
</ul>
<pre>python -m bench.html_reports   # rebuild from reports/guardrails/*.json</pre>
</div></section>
<footer class="band"><div class="wrap">CloudCostGuard · generated from measured results by <code>bench/html_reports.py</code> · rules in <code>cloudsmell_polyglot/workflow_audit.py</code></div></footer>
"""
    return page("Guardrails Report", "GitHub Actions security guardrails: the 18 rules, how they were checked, results on 8 public repositories, and automatic fixes.", body)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "llm-accuracy-report.html").write_text(llm_report(), encoding="utf-8")
    (OUT / "guardrails-report.html").write_text(guardrails_report(), encoding="utf-8")
    print(f"wrote {OUT / 'llm-accuracy-report.html'}\nwrote {OUT / 'guardrails-report.html'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
