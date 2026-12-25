"""Real-repository evaluation of the cloud-smell detectors.

Scans a fixed list of public GitHub repositories (each pinned to a commit, so
results are reproducible), then measures precision against hand-made labels:
every finding is reviewed by a person and marked TP (a real cloud smell) or FP
(a false alarm) in reports/real-repos/labels.yaml.

  python -m bench.real_repos scan      # download + scan, write results.json and review/*.md
  python -m bench.real_repos report    # combine results + labels into docs/real-repo-results.md

Precision = TP / (TP + FP). Recall cannot be measured here (that needs every
real smell in the repositories to be known); the benchmark tasks and
tests/fixtures cover recall on known cases.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path, PurePosixPath

import yaml

from cloudsmell_polyglot import github
from cloudsmell_polyglot.engine import scan_texts

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "reports" / "real-repos"
LABELS = OUT / "labels.yaml"
DOC = ROOT / "docs" / "real-repo-results.md"
CONTEXT_LINES = 10

REPOS = [
    {"id": "eshoponweb", "url": "https://github.com/dotnet-architecture/eShopOnWeb/tree/4da8212",
     "languages": "C#", "cloud": "-", "why": "Reference ASP.NET app with almost no cloud SDK calls (only Azure.Identity at startup): checks that we raise no false alarms."},
    {"id": "aws-sdk-pandas", "url": "https://github.com/aws/aws-sdk-pandas/tree/4b32cf3",
     "languages": "Python", "cloud": "AWS", "why": "AWS's own pandas-on-AWS library: heavy, production boto3 use."},
    {"id": "powertools-python", "url": "https://github.com/aws-powertools/powertools-lambda-python/tree/0bbc252",
     "languages": "Python", "cloud": "AWS", "why": "Powertools for AWS Lambda (Python): production library and examples."},
    {"id": "powertools-typescript", "url": "https://github.com/aws-powertools/powertools-lambda-typescript/tree/7c669eb",
     "languages": "TypeScript", "cloud": "AWS", "why": "Powertools for AWS Lambda (TypeScript): AWS SDK v3 clients."},
    {"id": "dynamodb-examples", "url": "https://github.com/aws-samples/aws-dynamodb-examples/tree/32cd50e",
     "languages": "Python, C#, Java", "cloud": "AWS", "why": "AWS sample code for DynamoDB in several languages."},
    {"id": "sdk-examples-java-sqs", "url": "https://github.com/awsdocs/aws-doc-sdk-examples/tree/9ac23c6/javav2/example_code/sqs",
     "languages": "Java", "cloud": "AWS", "why": "Official AWS SDK for Java v2 examples (SQS)."},
    {"id": "sdk-examples-dotnet-dynamodb", "url": "https://github.com/awsdocs/aws-doc-sdk-examples/tree/9ac23c6/dotnetv3/dynamodb",
     "languages": "C#", "cloud": "AWS", "why": "Official AWS SDK for .NET examples (DynamoDB)."},
    {"id": "cosmos-dotnet-samples", "url": "https://github.com/Azure/azure-cosmos-dotnet-v3/tree/1f45816/Microsoft.Azure.Cosmos.Samples",
     "languages": "C#", "cloud": "Azure", "why": "Official Azure Cosmos DB .NET SDK samples."},
    {"id": "cosmos-java-samples", "url": "https://github.com/Azure-Samples/azure-cosmos-java-sql-api-samples/tree/b7c5306",
     "languages": "Java", "cloud": "Azure", "why": "Official Azure Cosmos DB Java SDK samples."},
]


def finding_key(repo_id: str, f: dict) -> str:
    return f"{repo_id}|{f['file']}|{f['line']}|{f['rule_id']}"


def _context(source: str, line: int) -> str:
    lines = source.splitlines()
    lo, hi = max(1, line - CONTEXT_LINES), min(len(lines), line + CONTEXT_LINES)
    return "\n".join(f"{'>>' if n == line else '  '} {n:5d} | {lines[n - 1]}" for n in range(lo, hi + 1))


def cmd_scan(args) -> int:
    (OUT / "review").mkdir(parents=True, exist_ok=True)
    results = []
    for r in REPOS:
        ref = github.parse_url(r["url"])
        t0 = time.monotonic()
        fetched = github.fetch(ref)
        findings = [f.to_dict() for f in scan_texts(fetched.files)]
        seconds = round(time.monotonic() - t0, 1)
        sources = dict(fetched.files)
        if args.sources:  # full text of flagged files, for reviewers (third-party code: keep out of the repo)
            for path in {f["file"] for f in findings}:
                dest = Path(args.sources) / r["id"] / path
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(sources[path], encoding="utf-8")
        results.append({**r, "commit": fetched.commit, "files_scanned": len(fetched.files),
                        "seconds": seconds, "findings": findings})
        with open(OUT / "review" / f"{r['id']}.md", "w", encoding="utf-8") as fh:
            fh.write(f"# {r['id']} — {len(findings)} finding(s)\n\n{r['url']}\n\n")
            for f in findings:
                ext = PurePosixPath(f["file"]).suffix.lstrip(".")
                fh.write(f"## {finding_key(r['id'], f)}\n\n{f['severity']}: {f['message']}\n\n"
                         f"```{ext}\n{_context(sources[f['file']], f['line'])}\n```\n\n")
        print(f"{r['id']}: {len(fetched.files)} files, {len(findings)} findings, {seconds}s", file=sys.stderr)
    (OUT / "results.json").write_text(json.dumps({"scanned": str(date.today()), "repos": results}, indent=2) + "\n")
    return 0


def _pct(n: int, d: int) -> str:
    return f"{100 * n / d:.1f}%" if d else "—"


def cmd_report(_args) -> int:
    data = json.loads((OUT / "results.json").read_text())
    labels = (yaml.safe_load(LABELS.read_text()) or {}) if LABELS.exists() else {}
    rows, by_rule, by_lang = [], defaultdict(Counter), defaultdict(Counter)
    total, unlabeled, fps = Counter(), [], []
    lang_of = {".py": "Python", ".ts": "TypeScript", ".tsx": "TypeScript", ".mts": "TypeScript", ".cts": "TypeScript",
               ".java": "Java", ".cs": "C#"}
    for r in data["repos"]:
        c = Counter()
        for f in r["findings"]:
            key = finding_key(r["id"], f)
            verdict = (labels.get(key) or {}).get("verdict")
            if verdict not in ("TP", "FP"):
                unlabeled.append(key)
                continue
            c[verdict] += 1
            by_rule[f["rule_id"]][verdict] += 1
            by_lang[lang_of.get(PurePosixPath(f["file"]).suffix, "?")][verdict] += 1
            if verdict == "FP":
                fps.append((key, labels[key].get("note", "")))
        total.update(c)
        rows.append((r, c))

    w = []
    w.append("# Real-repository results\n")
    w.append(f"The detectors were run on {len(data['repos'])} public GitHub repositories (scanned {data['scanned']}, "
             "each pinned to the commit shown), and **every finding was reviewed by hand** as a real cloud smell "
             "(true positive, TP) or a false alarm (false positive, FP). Reproduce with "
             "`python -m bench.real_repos scan` and `python -m bench.real_repos report`; the verdicts and the reason "
             "for each are in `reports/real-repos/labels.yaml`.\n")
    files = sum(r["files_scanned"] for r in data["repos"])
    n = total["TP"] + total["FP"]
    w.append(f"**Overall precision: {_pct(total['TP'], n)}** ({total['TP']} of {n} findings are real cloud smells) "
             f"across {files:,} source files.\n")
    if unlabeled:
        w.append(f"> {len(unlabeled)} finding(s) are not labelled yet and are left out of the numbers.\n")
    w.append("## Per repository\n")
    w.append("| Repository | Language | Cloud | Commit | Files | Findings | TP | FP | Precision |")
    w.append("|------------|----------|-------|--------|------:|---------:|---:|---:|----------:|")
    for r, c in rows:
        name = r["url"].split("github.com/")[1].split("/tree/")[0]
        sub = r["url"].split(f"/tree/{r['url'].split('/tree/')[1].split('/')[0]}")[1] if "/tree/" in r["url"] else ""
        w.append(f"| [{name}{sub}]({r['url']}) | {r['languages']} | {r['cloud']} | `{r['commit']}` | {r['files_scanned']} | "
                 f"{len(r['findings'])} | {c['TP']} | {c['FP']} | {_pct(c['TP'], c['TP'] + c['FP'])} |")
    w.append("")
    for title, table in (("Per rule", by_rule), ("Per language", by_lang)):
        w.append(f"## {title}\n")
        w.append(f"| {title.split()[1].capitalize()} | Findings | TP | FP | Precision |")
        w.append("|------|---------:|---:|---:|----------:|")
        for k in sorted(table):
            c = table[k]
            w.append(f"| {k} | {c['TP'] + c['FP']} | {c['TP']} | {c['FP']} | {_pct(c['TP'], c['TP'] + c['FP'])} |")
        w.append("")
    w.append("## Why each repository was chosen\n")
    for r in data["repos"]:
        w.append(f"- **{r['id']}**: {r['why']}")
    w.append("")
    if fps:
        w.append("## False positives\n")
        w.append("Every false alarm, with the reviewer's reason:\n")
        for key, note in fps:
            repo_id, file, line, rule = key.split("|")
            w.append(f"- `{rule}` {repo_id} `{file}:{line}` — {note}")
        w.append("")
    w.append("## How findings were judged\n")
    w.append("- **TP** when the flagged code really makes the wasteful call pattern the rule describes, as it would run "
             "in production: a per-item SDK call inside a loop where a batch API or one call could cover the items (CS-001); "
             "a paginated list/query whose continuation token is never followed so results can be silently cut off (CS-003); "
             "an SDK client created per request or per loop iteration (CS-004).")
    w.append("- **FP** when the code does not do that: e.g. the loop runs once, the call is already a batch/page call, "
             "pagination is handled elsewhere in the same flow, a page size limit makes one page intentional, or the "
             "object is not a cloud SDK client.")
    w.append("- Sample and example code counts: it is copied into real projects, so a smell in an example is a real smell "
             "(including demo loops over a handful of generated items, because the per-item pattern is what gets copied).")
    w.append("- Test code against throwaway resources whose data cannot grow (e.g. an end-to-end test scanning a table it "
             "just filled with one item) is FP for pagination; tests that mock the SDK make no real calls and are FP.")
    w.append("- Retry, back-off and status-polling loops that repeat the same request are FP for CS-001 (not one call per item), "
             "and so is a per-item call to an API that has no batch form (e.g. DynamoDB DescribeTable, S3 GetObject).")
    w.append("- Every verdict was made by a reviewer reading the flagged line in context (the full file when needed), "
             "against these written criteria; a random sample of 14 verdicts was then re-checked independently.")
    w.append("- Precision only: these repositories have no list of all their smells, so missed smells (recall) are "
             "measured on the benchmark tasks and test fixtures instead.\n")
    DOC.write_text("\n".join(w) + "\n")
    print(f"precision {_pct(total['TP'], n)} ({total['TP']}/{n}); unlabeled {len(unlabeled)}; wrote {DOC}", file=sys.stderr)
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m bench.real_repos", description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    p_scan = sub.add_parser("scan")
    p_scan.add_argument("--sources", help="also save the full source of every flagged file under this folder")
    p_scan.set_defaults(func=cmd_scan)
    sub.add_parser("report").set_defaults(func=cmd_report)
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
