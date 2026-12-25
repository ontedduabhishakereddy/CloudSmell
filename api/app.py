"""HTTP API for the CloudCostGuard web UI.

Phase 1 (this module): scan + rule catalog. Phase 2/3: see bench_routes.py
(benchmarks, oracle, fixer, model runs, leaderboard) and guard_routes.py.

It wraps cloudsmell-polyglot; no analysis logic lives here. Uploaded code is
analysed in memory and never written to disk, and the API never reads
arbitrary server paths: only uploaded code and the built-in sample apps.

Run:  .venv/bin/python3.14 -m api.app        (or: ccg-web)
"""

from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path, PurePosixPath

import yaml
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from cloudsmell_polyglot import __version__ as ANALYZER_VERSION
from cloudsmell_polyglot.catalog import load_catalog
from cloudsmell_polyglot.config import CONFIG_FILE, WAIVERS_FILE, ConfigError, load_config, parse_waivers
from cloudsmell_polyglot.models import SEVERITY_ERROR, SEVERITY_WARNING
from cloudsmell_polyglot import github
from cloudsmell_polyglot import workflow_audit
from cloudsmell_polyglot.plugins import PLUGINS

ROOT = Path(__file__).resolve().parents[1]
CATALOG_PATH = ROOT / "smells" / "catalog.yaml"
MAPPING_PATH = ROOT / "docs" / "detector-mapping.md"
EXAMPLES_DIR = ROOT / "examples"
WEB_DIST = ROOT / "web" / "dist"

SAMPLES = {
    "bad_app": "Known-bad sample: N+1 calls, client per call, missing pagination.",
    "good_app": "Known-good sample: the same app written efficiently.",
    "ts_bad_app": "Known-bad TypeScript sample (AWS SDK v3 + Azure): N+1 calls, client per call, missing pagination.",
    "ts_good_app": "Known-good TypeScript sample: the same app written efficiently.",
    "java_bad_app": "Known-bad Java sample (AWS SDK v2 + Azure): N+1 calls, client per call, missing pagination.",
    "java_good_app": "Known-good Java sample: the same app written efficiently.",
    "cs_bad_app": "Known-bad C# sample (AWS SDK for .NET + Azure Cosmos DB): N+1 calls, client per call, missing pagination.",
    "cs_good_app": "Known-good C# sample: the same app written efficiently.",
}

MAX_FILES = 200
MAX_FILE_BYTES = 1_000_000
MAX_TOTAL_BYTES = 10_000_000


# ---------- models ----------

class SourceFile(BaseModel):
    path: str = Field(min_length=1, max_length=500)
    content: str


class ScanRequest(BaseModel):
    files: list[SourceFile] = Field(min_length=1)


class GitHubScanRequest(BaseModel):
    url: str = Field(min_length=1, max_length=500)
    ref: str | None = Field(default=None, max_length=200)


# ---------- catalog / mapping ----------

@lru_cache(maxsize=None)
def _catalog_raw() -> dict:
    return yaml.safe_load(CATALOG_PATH.read_text(encoding="utf-8"))


def _clean(text: str | None) -> str | None:
    return " ".join(text.split()) if text else None


@lru_cache(maxsize=None)
def _mapping_sections() -> dict[str, dict]:
    """Per-rule section of docs/detector-mapping.md plus the summary-table row."""
    if not MAPPING_PATH.is_file():
        return {}
    text = MAPPING_PATH.read_text(encoding="utf-8")
    out: dict[str, dict] = {}

    summary = re.search(r"^## Summary\n(.*?)(?=^## )", text, re.S | re.M)
    if summary:
        for row in summary.group(1).splitlines():
            cells = [c.strip() for c in row.strip().strip("|").split("|")]
            m = re.match(r"(CS-\d{3})", cells[0]) if len(cells) >= 4 else None
            if m:
                out.setdefault(m.group(1), {})["summary"] = {
                    "prior_detector": cells[2],
                    "what_we_add": cells[3],
                }

    for m in re.finditer(r"^## (CS-\d{3})[^\n]*\n(.*?)(?=^## |\Z)", text, re.S | re.M):
        out.setdefault(m.group(1), {})["markdown"] = m.group(2).strip()
    return out


def _rule_payload(raw: dict) -> dict:
    mapping = _mapping_sections().get(raw["id"], {})
    examples = raw.get("examples") or {}
    return {
        "id": raw["id"],
        "name": raw["name"],
        "status": raw["status"],
        "severity": raw.get("severity"),
        "languages": raw.get("languages") or [],
        "description": _clean(raw.get("description")),
        "detection": _clean(raw.get("detection")),
        "fix_hint": _clean(raw.get("fix_hint")),
        "limitations": _clean(raw.get("limitations")),
        "examples": {"bad": examples.get("bad"), "good": examples.get("good")} if examples else None,
        "mapping": mapping or None,
    }


# ---------- scanning ----------

def _safe_display_path(path: str) -> str:
    """Normalise an uploaded file's name for display (it is only a label)."""
    parts = [p for p in PurePosixPath(path.replace("\\", "/")).parts if p not in ("", ".", "..", "/")]
    return "/".join(parts) or "untitled.py"


def _enabled_rules() -> set[str] | None:
    return load_config(ROOT).enabled_rules


def scan_sources(files: list[SourceFile], max_files: int = MAX_FILES, max_total_bytes: int = MAX_TOTAL_BYTES) -> dict:
    if len(files) > max_files:
        raise HTTPException(413, f"too many files (max {max_files})")
    total = 0
    rules = load_catalog()
    enabled = _enabled_rules()
    findings, scanned, skipped, seen = [], [], [], set()
    waivers, has_config = [], False

    for f in files:
        size = len(f.content.encode("utf-8"))
        total += size
        if size > MAX_FILE_BYTES:
            raise HTTPException(413, f"{f.path}: file too large (max {MAX_FILE_BYTES // 1000} KB)")
        if total > max_total_bytes:
            raise HTTPException(413, f"upload too large (max {max_total_bytes // 1_000_000} MB in total)")

        path = _safe_display_path(f.path)
        if path in seen:
            raise HTTPException(422, f"duplicate file path: {path}")
        seen.add(path)

        # Project files at the root of the scanned set: the waiver file is applied
        # below; the config is only noted (a pull request adds one if it is missing).
        if path == WAIVERS_FILE:
            try:
                waivers = parse_waivers(f.content, WAIVERS_FILE)
            except ConfigError as e:
                raise HTTPException(422, str(e)) from None
            continue
        if path == CONFIG_FILE:
            has_config = True
            continue

        analyzer = PLUGINS.get(PurePosixPath(path).suffix)
        if analyzer is None:
            skipped.append({"path": path, "reason": "unsupported file type (Python, TypeScript, Java and C# are scanned)"})
            continue
        try:
            found = analyzer(f.content, path, rules)
        except SyntaxError as e:
            skipped.append({"path": path, "reason": f"could not parse: {e.msg} (line {e.lineno})"})
            continue
        scanned.append(path)
        findings += [x for x in found if enabled is None or x.rule_id in enabled]

    findings.sort()
    kept, waived = [], []
    for x in findings:
        hit = next((n for n, w in enumerate(waivers) if w.matches(x.file, x)), None)
        if hit is None:
            kept.append(x)
        else:
            waived.append({**x.to_dict(), "reason": waivers[hit].reason, "waiver": hit})
    errors = sum(1 for x in kept if x.severity == SEVERITY_ERROR)
    warnings = sum(1 for x in kept if x.severity == SEVERITY_WARNING)
    return {
        "findings": [x.to_dict() for x in kept],
        "summary": {
            "files_scanned": len(scanned),
            "errors": errors,
            "warnings": warnings,
            "total": len(kept),
            "waived": len(waived),
            "blocked": errors > 0,
            "exit_code": 1 if errors else 0,
        },
        "scanned": scanned,
        "skipped": skipped,
        # Accepted exceptions from cloudcostguard-waivers.yml (excluded from the counts above).
        "waived": waived,
        "waivers": [{"file": w.file, "rule": w.rule, "line": w.line, "reason": w.reason} for w in waivers],
        "has_config": has_config,
    }


def _sample_files(sample_id: str) -> list[dict]:
    if sample_id not in SAMPLES:
        raise HTTPException(404, f"unknown sample: {sample_id}")
    base = EXAMPLES_DIR / sample_id
    return [
        {"path": f"{sample_id}/{p.relative_to(base).as_posix()}", "content": p.read_text(encoding="utf-8")}
        for p in sorted(base.rglob("*"))
        if p.suffix in PLUGINS and "__pycache__" not in p.parts
    ]


# ---------- app ----------

def load_dotenv(path: Path) -> None:
    """Load KEY=VALUE lines from .env (e.g. OPENROUTER_API_KEY) without overriding the environment."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.removeprefix("export ").split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


load_dotenv(ROOT / ".env")

app = FastAPI(title="CloudCostGuard API", version=ANALYZER_VERSION)


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "version": ANALYZER_VERSION, "languages": sorted(PLUGINS)}


@app.get("/api/rules")
def list_rules() -> dict:
    raw = _catalog_raw()
    return {"version": raw.get("version"), "rules": [_rule_payload(r) for r in raw["rules"]]}


@app.get("/api/rules/{rule_id}")
def get_rule(rule_id: str) -> dict:
    for r in _catalog_raw()["rules"]:
        if r["id"] == rule_id.upper():
            return _rule_payload(r)
    raise HTTPException(404, f"unknown rule: {rule_id}")


@app.get("/api/samples")
def list_samples() -> dict:
    return {"samples": [
        {"id": sid, "description": desc, "files": _sample_files(sid)} for sid, desc in SAMPLES.items()
    ]}


@app.post("/api/scan")
def scan(req: ScanRequest) -> dict:
    return scan_sources(req.files)


@app.post("/api/scan/github")
def scan_github(req: GitHubScanRequest) -> dict:
    """Download a GitHub repository's archive and scan its Python, TypeScript, Java and C# files.
    Returns the scan result plus the source of every file with findings, and `guardrails`:
    the repository's GitHub Actions workflows checked against the security rules (workflow_audit)."""
    repo = github.parse_url(req.url, req.ref or None)
    if repo is None:
        raise HTTPException(422, "not a GitHub repository URL (expected https://github.com/owner/repo)")
    # One download: the source files to scan, plus the GitHub Actions workflow and repository settings
    # files for the guardrail check (always from the repository root, even when a folder is scanned).
    def keep(path: str) -> bool:
        return github._keep(PurePosixPath(path), repo) or workflow_audit.is_guardrail_file(path)

    try:
        fetched = github.fetch(repo, keep=keep)
    except github.GitHubError as e:
        raise HTTPException(502 if "cannot reach" in str(e) else 400, str(e)) from None
    guard_files = {p: c for p, c in fetched.files if workflow_audit.is_guardrail_file(p)}
    sources = [SourceFile(path=path, content=content) for path, content in fetched.files
               if path not in guard_files or github._keep(PurePosixPath(path), repo)]
    result = scan_sources(sources, max_files=github.MAX_FILES, max_total_bytes=github.MAX_TOTAL_BYTES)
    result["skipped"] = fetched.skipped + result["skipped"]
    # Files with findings (or waived findings) plus the project's waiver file and config,
    # so later rescans, Fix All and the pull request see the same waivers.
    keep = {f["file"] for f in result["findings"]} | {f["file"] for f in result["waived"]} | {WAIVERS_FILE, CONFIG_FILE}
    result["files"] = [{"path": s.path, "content": s.content} for s in sources if s.path in keep]
    info = github.repo_info(repo)
    result["repository"] = {
        "owner": repo.owner, "repo": repo.repo, "ref": repo.ref, "folder": repo.subpath,
        "commit": fetched.commit, "url": f"https://github.com/{repo.owner}/{repo.repo}", "truncated": fetched.truncated,
        # Fork status matters for raising a pull request (Phase 3): None = could not be checked.
        "fork": info.fork if info else None,
        "parent": info.parent if info else None,
        "default_branch": info.default_branch if info else None,
    }
    audit = workflow_audit.audit_repository(guard_files).to_dict()
    result["guardrails"] = {**audit, "files": guard_files}  # workflows plus dependabot.yml / CODEOWNERS (for Fix)
    return result


from .bench_routes import router as bench_router  # noqa: E402
from .fix_routes import router as fix_router  # noqa: E402
from .guard_routes import router as guard_router  # noqa: E402
from .pr_routes import router as pr_router  # noqa: E402
from .chat_routes import router as chat_router  # noqa: E402
from .agent_routes import router as agent_router  # noqa: E402
from .history_routes import router as history_router  # noqa: E402

app.include_router(bench_router)
app.include_router(guard_router)
app.include_router(fix_router)
app.include_router(pr_router)
app.include_router(chat_router)
app.include_router(agent_router)
app.include_router(history_router)


# Serve the built frontend (web/dist) when it exists, with SPA fallback.
if WEB_DIST.is_dir():
    app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(404)
        candidate = (WEB_DIST / full_path).resolve()
        if full_path and candidate.is_file() and WEB_DIST.resolve() in candidate.parents:
            return FileResponse(candidate)
        # index.html names the current build's chunks: never cache it, so a rebuild is picked up.
        return FileResponse(WEB_DIST / "index.html", headers={"Cache-Control": "no-cache"})


def main() -> None:
    import uvicorn
    uvicorn.run("api.app:app", host=os.environ.get("CCG_HOST", "127.0.0.1"),
                port=int(os.environ.get("CCG_PORT", "8787")))


if __name__ == "__main__":
    main()
