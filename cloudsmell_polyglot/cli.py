"""Command line interface: cloudsmell scan <paths> | cloudsmell guardrails <folder or URL> |
cloudsmell agent explain|fix|overview <folder> (oracle/agent/cli.py).

Exit codes: 0 = no error-severity findings, 1 = at least one error finding,
2 = usage or configuration error.
"""

from __future__ import annotations

import argparse
import json

import sys
from pathlib import Path

from . import __version__, github
from .config import ConfigError, load_config
from .engine import scan, scan_texts
from .models import SEVERITY_ERROR, Finding

MARKDOWN_MARKER = "<!-- cloudsmell-report -->"


def _rel(path: str, root: Path) -> str:
    p = Path(path)
    if not p.is_absolute():
        return path
    try:
        return p.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path


def _summary(findings: list[Finding]) -> tuple[int, int]:
    errors = sum(f.severity == SEVERITY_ERROR for f in findings)
    return errors, len(findings) - errors


def _print_text(findings, waived) -> None:
    for f in findings:
        print(f"{f.file}:{f.line}: {f.rule_id} [{f.severity}] {f.message}")
    errors, warnings = _summary(findings)
    line = f"\n{len(findings)} finding(s): {errors} error(s), {warnings} warning(s)"
    if waived:
        line += f"; {len(waived)} waived"
    print(line)


def _print_markdown(findings, waived) -> None:
    errors, warnings = _summary(findings)
    print(MARKDOWN_MARKER)
    if not findings:
        print("### CloudCostGuard: no cloud smells found")
    else:
        print(f"### CloudCostGuard: {len(findings)} cloud smell(s) ({errors} error(s), {warnings} warning(s))\n")
        print("| Severity | Rule | Location | Message |")
        print("|----------|------|----------|---------|")
        for f in findings:
            print(f"| {f.severity} | {f.rule_id} | `{f.file}:{f.line}` | {f.message} |")
    if waived:
        print(f"\n{len(waived)} finding(s) waived (see waiver files).")
    if errors:
        print("\nError-severity smells block the merge. Fix them, or add a waiver with a reason.")


def cmd_scan(args, parser) -> int:
    if args.staged and args.paths:
        parser.error("--staged does not take paths")
    if not args.staged and not args.paths:
        parser.error("give one or more paths, or --staged")

    try:
        if args.staged:
            from .staged import repo_root, scan_staged

            root = repo_root()
            config = load_config(root, args.config)
            findings = scan_staged(root)
        else:
            repos = [github.parse_url(p) for p in args.paths if github.is_github_url(p)]
            local = [p for p in args.paths if not github.is_github_url(p)]
            missing = [p for p in local if not Path(p).exists()]
            if missing:
                parser.error(f"path not found: {', '.join(missing)}")
            config = load_config(local[0] if local else Path.cwd(), args.config)
            findings = scan(local) if local else []
            for repo in repos:
                fetched = github.fetch(repo)
                prefix = f"{repo.owner}/{repo.repo}/"
                findings += scan_texts([(prefix + path, source) for path, source in fetched.files])
                note = f"cloudsmell: {repo.label} at {fetched.commit}: {len(fetched.files)} file(s) scanned"
                if fetched.skipped:
                    note += f", {len(fetched.skipped)} skipped"
                info = github.repo_info(repo)
                if info and info.fork:
                    note += f"; fork of {info.parent}"
                elif info:
                    note += "; not a fork (to raise a pull request later, fork it and scan your fork's URL)"
                if fetched.truncated:
                    note += f" (stopped at the {github.MAX_FILES}-file / {github.MAX_TOTAL_BYTES // 1_000_000} MB limit)"
                print(note, file=sys.stderr)
            findings.sort()
    except ConfigError as e:
        print(f"cloudsmell: {e}", file=sys.stderr)
        return 2
    except github.GitHubError as e:
        print(f"cloudsmell: {e}", file=sys.stderr)
        return 2

    kept, waived = config.apply(findings)
    if args.staged:
        kept = [f.__class__(_rel(f.file, config.root), f.line, f.rule_id, f.message, f.severity) for f in kept]

    if args.format == "json":
        out = {"findings": [f.to_dict() for f in kept]}
        if waived:
            out["waived"] = [{**f.to_dict(), "reason": w.reason, "waiver_file": w.source} for f, w in waived]
        json.dump(out, sys.stdout, indent=2)
        print()
    elif args.format == "markdown":
        _print_markdown(kept, waived)
    else:
        _print_text(kept, waived)
    return 1 if any(f.severity == SEVERITY_ERROR for f in kept) else 0


def cmd_guardrails(args, parser) -> int:
    """Audit GitHub Actions workflows (and repository settings files) against the GHA rules."""
    from . import workflow_audit as wa

    if github.is_github_url(args.target):
        repo = github.parse_url(args.target)
        try:
            fetched = github.fetch(repo, keep=wa.is_guardrail_file)
        except github.GitHubError as e:
            print(f"cloudsmell: {e}", file=sys.stderr)
            return 2
        files, label = dict(fetched.files), f"{repo.label} at {fetched.commit}"
    else:
        root = Path(args.target)
        if not root.is_dir():
            parser.error(f"not a directory: {args.target}")
        files, label = wa.read_local(root), str(root)
    if args.fix:
        return _guardrails_fix(args, parser, files, label, root=None if github.is_github_url(args.target) else Path(args.target))
    result = wa.audit_repository(files)
    s = result.summary

    if args.format == "json":
        json.dump({"target": label, **result.to_dict()}, sys.stdout, indent=2)
        print()
    else:
        md = args.format == "markdown"
        print(f"{'### ' if md else ''}Guardrails: {label}: {s['workflows']} workflow(s), "
              f"{s['issues']} issue(s) ({s['errors']} error(s), {s['warnings']} warning(s)), {s['rules_checked']} rules checked")
        if not s["workflows"]:
            print("No GitHub Actions workflows found (.github/workflows/*.yml).")
        for w in result.workflows:
            for i in w["issues"]:
                where = f"{w['path']}:{i['line']}" if i["line"] else w["path"]
                job = f" [{i['job']}]" if i["job"] else ""
                print(f"{'- ' if md else ''}{where}: {i['rule_id']} [{i['severity']}]{job} {i['message']}")
        for i in result.repository:
            print(f"{'- ' if md else ''}{i['path']}: {i['rule_id']} [{i['severity']}] {i['message']}")
        if s["issues"]:
            print("\nRule details and fixes: docs/guardrails.md")
    return 1 if s["errors"] else 0


def _guardrails_fix(args, parser, files: dict[str, str], label: str, root: Path | None) -> int:
    from . import workflow_fix as wf

    if args.codeowners and wf.clean_codeowners(args.codeowners) is None:
        parser.error("--codeowners takes GitHub users or teams such as @alice or @my-org/platform")
    if not 1 <= args.timeout_minutes <= 360:
        parser.error("--timeout-minutes must be between 1 and 360")
    state = wf.fix_repository(files, timeout_minutes=args.timeout_minutes, codeowners=args.codeowners)
    check = wf.recheck(files, state)
    if args.format == "json":
        json.dump({"target": label, **state.to_dict(), "recheck": check}, sys.stdout, indent=2)
        print()
    else:
        for f in state.files:
            if f.fixed is None:
                continue
            if root is not None:
                dest = root / f.path
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(f.fixed, encoding="utf-8")
                print(f"fixed  {f.path}")
            else:
                sys.stdout.write(f.diff)
        for i in state.issues:
            if i.status == "fixed" and i.reason:
                print(f"check  {i.file}: {i.rule_id} {i.reason}")
        for i in state.issues:
            if i.status != "fixed":
                print(f"manual {i.file}: {i.rule_id} {i.message} ({i.reason})")
        s = state.to_dict()["summary"]
        print(f"\nGuardrails fix: {label}: {s['fixed']} of {s['total']} finding(s) fixed in {s['files_changed']} file(s); "
              f"{check['before']['issues']} finding(s) before, {check['after']['issues']} after.")
        if root is None and s["files_changed"]:
            print("Nothing was written (remote repository). Use a local checkout, or the web UI's Commit & PR.")
    return 1 if check["after"]["errors"] else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cloudsmell", description="Find cloud smells in application code.")
    parser.add_argument("--version", action="version", version=f"cloudsmell {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    p_scan = sub.add_parser("scan", help="scan files or directories")
    p_scan.add_argument("paths", nargs="*",
                        help="files, directories, or GitHub repository URLs "
                             "(https://github.com/owner/repo[/tree/<ref>[/<folder>]]); "
                             "set GITHUB_TOKEN for private repositories")
    p_scan.add_argument("--staged", action="store_true", help="scan the staged version of changed files (pre-commit)")
    p_scan.add_argument("--format", choices=["json", "text", "markdown"], default="json",
                        help="output format (default: json)")
    p_scan.add_argument("--config", help=f"config file (default: nearest .cloudcostguard.yml)")
    p_guard = sub.add_parser("guardrails", help="check GitHub Actions workflows against the security guardrails")
    p_guard.add_argument("target", help="repository folder, or a GitHub repository URL")
    p_guard.add_argument("--format", choices=["json", "text", "markdown"], default="text",
                         help="output format (default: text)")
    p_guard.add_argument("--fix", action="store_true",
                         help="fix what can be fixed safely: in place for a folder; for a URL, print the changes")
    p_guard.add_argument("--timeout-minutes", type=int, default=30, help="timeout added to jobs without one (default: 30)")
    p_guard.add_argument("--codeowners", help="owner(s) for .github/workflows/ in CODEOWNERS, e.g. @my-org/platform")
    try:
        from oracle.agent import cli as agent_cli  # the agent ships with the oracle package
    except ImportError:
        agent_cli = None
    if agent_cli:
        agent_cli.add_parser(sub)
    args = parser.parse_args(argv)
    if args.command == "agent":
        return agent_cli.run(args)
    if args.command == "guardrails":
        return cmd_guardrails(args, parser)
    return cmd_scan(args, parser)


if __name__ == "__main__":
    sys.exit(main())
