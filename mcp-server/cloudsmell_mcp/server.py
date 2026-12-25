"""MCP server for IDEs and coding agents:

  cloudsmell_scan        paths -> findings JSON
  cloudsmell_explain     rule_id -> plain-English description, fix hint, impact and risks
  cloudsmell_analyze     folder -> every finding explained: Finding -> Rationale ->
                         What to fix -> Production impact -> Reliability (no LLM)
  cloudsmell_verify_fix  proposed new file contents -> syntax, re-scan and (with
                         verify.test_command) tests before/after with API call counts.
                         It never writes files: the IDE shows the change for approval.
  cloudsmell_overview    scope, data policy, approval rules, reliability figures

Relative paths are resolved against CLOUDSMELL_WORKSPACE (set it to the
workspace folder in the client config), or the server's working directory.
Waivers and enabled rules come from the workspace's .cloudcostguard.yml.
"""

from __future__ import annotations

import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from cloudsmell_polyglot.catalog import explain, load_catalog
from cloudsmell_polyglot.config import ConfigError, load_config
from cloudsmell_polyglot.engine import scan
from cloudsmell_polyglot.models import SEVERITY_ERROR

server = MCPServer(
    name="cloudsmell",
    instructions=(
        "Finds cloud smells (wasteful cloud SDK usage such as N+1 calls, missing pagination, "
        "and clients created per call) in Python, TypeScript, Java and C# code. Static rules "
        "detect; you explain and fix. Call cloudsmell_analyze for findings with the reason, the "
        "concrete fix and its risks; propose the change to the user as a diff; call "
        "cloudsmell_verify_fix with the new contents before saying it works, and report its "
        "status (passed / failed / not_verified) as given. Do not promise dollar savings: "
        "effects must be confirmed with staging and production metrics. Only write files "
        "after the user approves; never commit, push or merge on your own."
    ),
)


def _workspace() -> Path:
    return Path(os.environ.get("CLOUDSMELL_WORKSPACE") or os.getcwd()).resolve()


def _rel(path: str, root: Path) -> str:
    try:
        return Path(path).resolve().relative_to(root).as_posix()
    except ValueError:
        return path


@server.tool()
def cloudsmell_scan(paths: list[str]) -> dict:
    """Scan files or directories for cloud smells.

    Args:
        paths: Files or directories, absolute or relative to the workspace.

    Returns findings (rule_id, file, line, message, severity), how many were
    waived, and whether any error-severity smell would block a commit.
    """
    root = _workspace()
    resolved = [Path(p) if Path(p).is_absolute() else root / p for p in paths]
    missing = [str(p) for p in resolved if not p.exists()]
    if missing:
        return {"error": f"path not found: {', '.join(missing)}"}
    try:
        config = load_config(resolved[0])
    except ConfigError as e:
        return {"error": str(e)}
    kept, waived = config.apply(scan([str(p) for p in resolved]))
    findings = [{**f.to_dict(), "file": _rel(f.file, root)} for f in kept]
    return {
        "findings": findings,
        "waived": len(waived),
        "blocking": any(f.severity == SEVERITY_ERROR for f in kept),
    }


@server.tool()
def cloudsmell_explain(rule_id: str) -> dict:
    """Explain a cloud smell rule in plain English, with a fix hint.

    Args:
        rule_id: Rule ID such as CS-001.
    """
    try:
        out = explain(rule_id)
    except KeyError:
        return {"error": f"unknown rule '{rule_id}'", "known_rules": sorted(load_catalog())}
    try:
        from oracle.agent import knowledge
        raw = knowledge._catalog().get(out["rule_id"], {})
        out = {**out, "impact": raw.get("impact"), "risks": raw.get("risks"),
               "production_checks": raw.get("production_checks")}
    except ImportError:
        pass
    return out


def _folder(path: str) -> Path:
    p = Path(path)
    return (p if p.is_absolute() else _workspace() / p).resolve()


@server.tool()
def cloudsmell_analyze(path: str = ".", finding_id: str | None = None) -> dict:
    """Scan a folder and explain each finding: evidence, why it matters (cost, latency,
    throttling, reliability), what to fix and its basis, production impact and risks, and
    how reliable the rule is (measured precision, with the method).

    Args:
        path: Folder to analyze, absolute or relative to the workspace (default: workspace).
        finding_id: Only this finding, e.g. F2.
    """
    from oracle.agent import cli as agent_cli
    from oracle.agent import core
    from oracle.agent.audit import AuditLog

    root = _folder(path)
    if not root.is_dir():
        return {"error": f"not a folder: {root}"}
    try:
        result, files, _ = agent_cli._scan_folder(root)
    except ConfigError as e:
        return {"error": str(e)}
    analysis = core.analyze(files, result, audit=AuditLog(root / agent_cli.AUDIT_PATH), surface="mcp")
    if finding_id:
        analysis["cards"] = [c for c in analysis["cards"] if c["id"] == finding_id.upper()]
    return analysis


@server.tool()
def cloudsmell_verify_fix(changes: dict[str, str], path: str = ".") -> dict:
    """Check a proposed fix without writing it: syntax, re-scan (are the findings gone, is
    anything new?) and, when .cloudcostguard.yml sets verify.test_command, the tests before
    and after on a temporary copy, with cloud API calls counted (Python/pytest).

    Args:
        changes: {file path relative to the folder: complete new file content}.
        path: The project folder (default: workspace).
    """
    from oracle.agent import verify
    from oracle.agent.audit import AuditLog
    from oracle.agent.cli import AUDIT_PATH
    from oracle.autofix import _check, _new_smells

    root = _folder(path)
    try:
        cfg = load_config(root)
    except ConfigError as e:
        return {"error": str(e)}
    rules = load_catalog()
    files = {}
    for rel, new in changes.items():
        target = (root / rel).resolve()
        if root not in target.parents or not target.is_file():
            return {"error": f"not a file in {root}: {rel}"}
        old = target.read_text(encoding="utf-8", errors="replace")
        checks = []
        try:
            before, after = _check(old, rel, old, rules), _check(new, rel, old, rules)
            checks.append(verify.check("syntax", "passed", "The changed file parses."))
            new_smells = _new_smells(before, after)
            gone = len(before) - (len(after) - len(new_smells))
            status = "failed" if new_smells or gone <= 0 else "passed"
            summary = f"Re-scan: {gone} of {len(before)} finding(s) gone"
            summary += (", new: " + "; ".join(f"{f.rule_id} line {f.line}" for f in new_smells)) if new_smells \
                else ", no new smell introduced"
            checks.append(verify.check("rescan", status, summary + ".", before=len(before), after=len(after)))
        except ValueError as e:
            checks.append(verify.check("syntax", "failed", str(e)))
        files[rel] = checks
    if all(c["status"] != "failed" for cs in files.values() for c in cs):
        local = verify.verify_local(root, changes, cfg.verify)
        files = {rel: cs + local for rel, cs in files.items()}
    else:
        files = {rel: cs + [verify.check("tests", "not_run", "Tests were not run: fix the failed checks first.")]
                 for rel, cs in files.items()}
    result = {rel: {**verify.overall(cs), "checks": cs} for rel, cs in files.items()}
    log = AuditLog(root / AUDIT_PATH)
    for rel, v in result.items():
        log.record("verification", file=rel, surface="mcp", status=v["status"], verification=v["summary"],
                   checks=[{k: c[k] for k in ("name", "status", "summary")} for c in v["checks"]])
    return {"files": result, "written": False,
            "note": "Nothing was written. Show the diff to the user and apply it only after they approve."}


@server.tool()
def cloudsmell_overview() -> dict:
    """What the agent supports, what is sent to an LLM, the approval rules, and the measured
    reliability figures with how they were calculated."""
    from oracle.agent import core
    return core.overview()


def main() -> None:
    server.run("stdio")


if __name__ == "__main__":
    main()
