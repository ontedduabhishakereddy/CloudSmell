"""How reliable a detection and a proposed fix are, from measured data only.

Three separate measures, never blended into one score:

1. Detection precision on real code: the share of findings that a person judged
   to be a real cloud smell, from the hand-labelled scan of public repositories
   (reports/real-repos/results.json + labels.yaml, see docs/real-repo-results.md).
   Given per rule and language when enough findings were labelled there.
2. Detection regression check: the labelled corpus written for the detectors
   (bench/false_positives.py). Catches regressions; it is not a real-world number.
3. Fix quality on the benchmark: of the benchmark tasks the LLM fixer was run
   on, how many still pass their tests afterwards, and how many smells per rule
   were removed (reports/llm-accuracy/*.json, see docs/llm-accuracy.md).

What happened in the current run (re-scan, tests, API calls) is reported by
verification, not here. When the data behind a measure is missing, the measure
says so instead of showing a number.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path, PurePosixPath

import yaml

ROOT = Path(__file__).resolve().parents[2]
REAL_REPOS = ROOT / "reports" / "real-repos"
LLM_ACCURACY = ROOT / "reports" / "llm-accuracy"
FIX_CONDITION = "few-shot"  # the prompt the website's Fix All uses (worked examples included)
MIN_SAMPLE = 10             # fewer labelled findings than this: fall back to the rule's overall number

LANGUAGES = {".py": "python", ".ts": "typescript", ".tsx": "typescript", ".mts": "typescript", ".cts": "typescript",
             ".js": "typescript", ".java": "java", ".cs": "csharp"}
LANGUAGE_NAMES = {"python": "Python", "typescript": "TypeScript", "java": "Java", "csharp": "C#"}


def language_of(path: str) -> str | None:
    return LANGUAGES.get(PurePosixPath(path).suffix.lower())


def is_test_path(path: str) -> bool:
    parts = [p.lower() for p in PurePosixPath(path).parts]
    name = parts[-1] if parts else ""
    return (any(p in ("test", "tests", "__tests__", "testing", "spec", "specs") or p.endswith(".tests") for p in parts[:-1])
            or name.startswith("test_") or name.endswith(("_test.py", ".test.ts", ".spec.ts", "tests.cs", "test.java")))


@dataclass
class Measure:
    """One measured ratio with what it means and how it was calculated."""
    name: str
    numerator: int
    denominator: int
    meaning: str
    method: str
    source: str
    scope: str

    @property
    def percent(self) -> float | None:
        return round(100 * self.numerator / self.denominator, 1) if self.denominator else None

    def to_dict(self) -> dict:
        return {**asdict(self), "percent": self.percent}


# ---------------------------------------------------------------- data

@lru_cache(maxsize=1)
def _labelled() -> list[dict] | None:
    """Every labelled real-repo finding: {rule_id, language, test, verdict}."""
    results, labels = REAL_REPOS / "results.json", REAL_REPOS / "labels.yaml"
    if not results.is_file() or not labels.is_file():
        return None
    data = json.loads(results.read_text(encoding="utf-8"))
    verdicts = yaml.safe_load(labels.read_text(encoding="utf-8")) or {}
    rows = []
    for repo in data["repos"]:
        for f in repo["findings"]:
            v = (verdicts.get(f"{repo['id']}|{f['file']}|{f['line']}|{f['rule_id']}") or {}).get("verdict")
            if v in ("TP", "FP"):
                rows.append({"rule_id": f["rule_id"], "language": language_of(f["file"]), "test": is_test_path(f["file"]),
                             "verdict": v, "repo": repo["id"]})
    return rows


@lru_cache(maxsize=1)
def _real_repo_meta() -> dict:
    data = json.loads((REAL_REPOS / "results.json").read_text(encoding="utf-8"))
    return {"repos": len(data["repos"]), "scanned": data.get("scanned")}


@lru_cache(maxsize=4)
def _fix_run(condition: str = FIX_CONDITION) -> dict | None:
    p = LLM_ACCURACY / f"{condition}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


@lru_cache(maxsize=1)
def regression() -> Measure | None:
    """The detector regression check on the labelled corpus (run live; it takes well under a second)."""
    try:
        from bench.false_positives import DEFAULT_CORPUS, measure
        r = measure(DEFAULT_CORPUS)
    except Exception:  # noqa: BLE001 - benchmark files absent in an installed package
        return None
    found = r["findings"]
    fps = r["false_positives"] if isinstance(r["false_positives"], int) else len(r["false_positives"])
    return Measure(
        "Detection regression check", found - fps, found,
        "share of findings on the labelled sample corpus that are marked as intended smells",
        "Scan the corpus (examples/, tests/fixtures/naive/, every benchmark task's golden/); a finding counts as "
        "correct when the line carries a `# smell: CS-xxx` marker for that rule. The corpus was written for the "
        "detectors, so this guards against regressions and is not a real-world precision.",
        "bench/false_positives.py", "built-in labelled corpus")


# ---------------------------------------------------------------- detection

def _precision(rows: list[dict], name: str, scope: str) -> Measure:
    c = Counter(r["verdict"] for r in rows)
    meta = _real_repo_meta()
    return Measure(
        name, c["TP"], c["TP"] + c["FP"],
        "share of findings that a reviewer judged to be a real cloud smell (precision); it does not measure missed smells",
        f"Every finding from scanning {meta['repos']} public GitHub repositories at pinned commits (scanned "
        f"{meta['scanned']}) was judged by hand as real (TP) or a false alarm (FP) with written criteria. "
        "Precision = TP / (TP + FP) over the findings in this scope.",
        "reports/real-repos/labels.yaml, docs/real-repo-results.md", scope)


def detection(rule_id: str, path: str | None = None) -> dict:
    """Detection reliability for a finding of `rule_id` in `path` (or for the rule overall)."""
    rows = _labelled()
    if rows is None:
        return {"available": False, "reason": "the labelled real-repository data (reports/real-repos) is not installed"}
    lang = language_of(path) if path else None
    out: dict = {"available": True}
    rule_rows = [r for r in rows if r["rule_id"] == rule_id]
    out["rule"] = _precision(rule_rows, f"{rule_id} precision on real code", f"{rule_id}, all languages").to_dict()
    if lang:
        lr = [r for r in rule_rows if r["language"] == lang]
        m = _precision(lr, f"{rule_id} precision in {LANGUAGE_NAMES[lang]}", f"{rule_id}, {LANGUAGE_NAMES[lang]}")
        out["rule_language"] = m.to_dict()
        out["best"] = "rule_language" if len(lr) >= MIN_SAMPLE else "rule"
        if len(lr) < MIN_SAMPLE:
            out["note"] = (f"Only {len(lr)} {rule_id} finding(s) in {LANGUAGE_NAMES[lang]} were labelled, too few for a "
                           f"language-specific figure; the rule's overall figure is the better guide.")
    else:
        out["best"] = "rule"
    if path is not None:
        test = is_test_path(path)
        tr = [r for r in rule_rows if r["test"] == test]
        where = "test code" if test else "non-test code"
        out["context"] = _precision(tr, f"{rule_id} precision in {where}", f"{rule_id}, findings in {where}").to_dict()
        if test:
            out["test_code"] = True
    return out


# ---------------------------------------------------------------- fix quality

def fix_quality(rule_id: str | None = None, path: str | None = None) -> dict:
    """How well the LLM fixer did on the benchmark (not on this repository)."""
    data = _fix_run()
    if data is None:
        return {"available": False, "reason": "no LLM accuracy run is recorded (reports/llm-accuracy)"}
    rs = data["results"]
    tasks = [r for r in rs if "before" in r]
    passing = [r for r in tasks if r.get("after") and r["after"]["tests_pass"]]
    broke = [r for r in tasks if r["before"]["tests_pass"] and r.get("after") and not r["after"]["tests_pass"]]
    head = (f"The website's Fix All prompt ({data['condition']}) was run with {data['model']} on {data['date']} over "
            f"{len(rs)} benchmark files ({len(tasks)} of them benchmark tasks with tests).")
    out: dict = {"available": True, "model": data["model"], "date": data["date"], "condition": data["condition"]}
    out["tests_pass"] = Measure(
        "Fixed benchmark tasks whose tests pass", len(passing), len(tasks),
        "share of benchmark tasks whose functional tests pass after the LLM's fix (behaviour kept)",
        head + " After the fix each task's tests were run on the emulator; tests_pass = passing tasks / tasks.",
        "reports/llm-accuracy/few-shot.json, docs/llm-accuracy.md", "all benchmark tasks").to_dict()
    out["broke"] = {"count": len(broke), "of": len(tasks),
                    "meaning": "tasks whose tests passed before the fix and failed after it (the fix changed behaviour)"}
    calls_b = sum(r["before"]["calls"] for r in passing)
    calls_a = sum(r["after"]["calls"] for r in passing)
    out["api_calls"] = {"before": calls_b, "after": calls_a,
                        "meaning": "emulator API calls counted while running the tests of the tasks that pass after the fix"}
    if rule_id:
        issues = [i for r in rs for i in r["issues"] if i["rule_id"] == rule_id]
        lang = language_of(path) if path else None
        out["rule"] = Measure(
            f"{rule_id} smells removed by the fixer", sum(i["status"] == "fixed" for i in issues), len(issues),
            "share of this rule's findings that were gone after the fix (re-scan); behaviour is checked by the tests figure",
            head + f" Removed = {rule_id} findings absent when the fixed file is scanned again / {rule_id} findings before.",
            "reports/llm-accuracy/few-shot.json", f"{rule_id}, all languages").to_dict()
        if lang:
            li = [i for r in rs if r["language"].lower().replace("#", "sharp") == lang for i in r["issues"]
                  if i["rule_id"] == rule_id]
            if li:
                out["rule_language"] = Measure(
                    f"{rule_id} smells removed in {LANGUAGE_NAMES[lang]}", sum(i["status"] == "fixed" for i in li), len(li),
                    "as above, for this language only", head, "reports/llm-accuracy/few-shot.json",
                    f"{rule_id}, {LANGUAGE_NAMES[lang]}").to_dict()
                if len(li) < MIN_SAMPLE:
                    out["note"] = (f"Only {len(li)} {rule_id} finding(s) in {LANGUAGE_NAMES[lang]} are in the benchmark, "
                                   "too few for a language-specific figure; use the rule's overall figure.")
    out["limits"] = ("Measured on benchmark tasks written for this project, with one model; your code, model and "
                     "settings can do better or worse. The verification of this run says what was checked on your code.")
    return out


def summary() -> dict:
    """Every measure, for the website's reliability page and the chatbot."""
    from cloudsmell_polyglot.catalog import load_catalog
    active = [r for r in load_catalog().values() if r.status == "active"]
    det = {r.id: detection(r.id) for r in active}
    langs = {}
    rows = _labelled() or []
    for rule in active:
        for lang in LANGUAGE_NAMES:
            lr = [r for r in rows if r["rule_id"] == rule.id and r["language"] == lang]
            if lr:
                langs.setdefault(rule.id, {})[lang] = _precision(
                    lr, f"{rule.id} precision in {LANGUAGE_NAMES[lang]}", f"{rule.id}, {LANGUAGE_NAMES[lang]}").to_dict()
    overall = _precision(rows, "Detection precision on real code", "all rules and languages").to_dict() if rows else None
    reg = regression()
    return {
        "detection": {"overall": overall, "by_rule": det, "by_rule_language": langs,
                      "test_code": _precision([r for r in rows if r["test"]], "Precision in test code",
                                              "findings in test files").to_dict() if rows else None,
                      "non_test_code": _precision([r for r in rows if not r["test"]], "Precision outside test code",
                                                  "findings outside test files").to_dict() if rows else None,
                      "regression": reg.to_dict() if reg else None},
        "fix": {r.id: fix_quality(r.id) for r in active} | {"overall": fix_quality()},
        "principles": [
            "Detection and fix quality are measured separately and never combined into one score.",
            "Every number comes from a recorded benchmark or labelled data; the method and source are shown with it.",
            "Precision says how often a finding is real; it does not say how many smells were missed (recall).",
            "This run's verification (re-scan, tests, API calls) is reported separately for each fix.",
        ],
    }
