"""Phase 3: config + waivers, pre-commit hook, markdown output, MCP server."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from cloudsmell_polyglot.cli import main
from cloudsmell_polyglot.config import ConfigError, load_config

ROOT = Path(__file__).resolve().parents[1]
BAD = ROOT / "examples" / "bad_app" / "handler.py"
VENV_BIN = Path(sys.executable).parent


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


# -- config and waivers -----------------------------------------------------

def test_defaults_without_config(tmp_path):
    cfg = load_config(tmp_path)
    assert cfg.enabled_rules is None and cfg.waivers == [] and cfg.llm.model == "claude-opus-5-5"


def test_waiver_suppresses_finding(tmp_path, capsys):
    shutil.copy(BAD, tmp_path / "handler.py")
    write(tmp_path / ".cloudcostguard.yml", "waivers: [w.yml]\n")
    write(tmp_path / "w.yml", "waivers:\n  - file: handler.py\n    rule: CS-001\n    reason: small fixed list\n")
    assert main(["scan", str(tmp_path)]) == 1  # CS-004 still an error
    out = json.loads(capsys.readouterr().out)
    assert {f["rule_id"] for f in out["findings"]} == {"CS-003", "CS-004"}
    assert out["waived"][0]["rule_id"] == "CS-001" and out["waived"][0]["reason"] == "small fixed list"


def test_waiver_with_line_only_matches_that_line(tmp_path, capsys):
    shutil.copy(BAD, tmp_path / "handler.py")
    write(tmp_path / ".cloudcostguard.yml", "waivers: [w.yml]\n")
    write(tmp_path / "w.yml", "waivers:\n  - {file: '*.py', rule: '*', line: 12, reason: ok}\n")
    main(["scan", str(tmp_path)])
    assert [f["line"] for f in json.loads(capsys.readouterr().out)["findings"]] == [15, 21]


def test_waiver_without_reason_is_rejected(tmp_path, capsys):
    shutil.copy(BAD, tmp_path / "handler.py")
    write(tmp_path / ".cloudcostguard.yml", "waivers: [w.yml]\n")
    write(tmp_path / "w.yml", "waivers:\n  - {file: handler.py, rule: CS-001}\n")
    assert main(["scan", str(tmp_path)]) == 2
    assert "needs a 'reason'" in capsys.readouterr().err


def test_enabled_rules_filter(tmp_path, capsys):
    shutil.copy(BAD, tmp_path / "handler.py")
    write(tmp_path / ".cloudcostguard.yml", "rules:\n  enabled: [CS-003]\n")
    assert main(["scan", str(tmp_path)]) == 0
    assert [f["rule_id"] for f in json.loads(capsys.readouterr().out)["findings"]] == ["CS-003"]


def test_llm_config(tmp_path):
    write(tmp_path / ".cloudcostguard.yml", "llm:\n  provider: openai\n  model: some-model\n")
    cfg = load_config(tmp_path)
    assert (cfg.llm.provider, cfg.llm.model, cfg.llm.api_key_env) == ("openai", "some-model", "OPENAI_API_KEY")
    write(tmp_path / ".cloudcostguard.yml", "llm:\n  provider: other\n")
    with pytest.raises(ConfigError):
        load_config(tmp_path)


def test_markdown_format(capsys):
    main(["scan", str(BAD.parent), "--format", "markdown"])
    out = capsys.readouterr().out
    assert out.startswith("<!-- cloudsmell-report -->")
    assert "| error | CS-001 |" in out and "block the merge" in out


# -- pre-commit hook --------------------------------------------------------

@pytest.fixture
def repo(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    return tmp_path


def run_hook(repo):
    env = {**os.environ, "PATH": f"{VENV_BIN}{os.pathsep}{os.environ['PATH']}"}
    return subprocess.run([str(ROOT / "hooks" / "pre-commit")], cwd=repo, env=env, capture_output=True, text=True)


def stage(repo, *paths):
    subprocess.run(["git", "add", *paths], cwd=repo, check=True)


def test_hook_blocks_known_bad_snippet(repo):
    shutil.copy(BAD, repo / "handler.py")
    stage(repo, "handler.py")
    result = run_hook(repo)
    assert result.returncode == 1
    assert "handler.py:15: CS-001 [error]" in result.stdout
    assert "commit blocked" in result.stderr


def test_hook_allows_clean_code(repo):
    shutil.copy(ROOT / "examples" / "good_app" / "handler.py", repo / "handler.py")
    stage(repo, "handler.py")
    assert run_hook(repo).returncode == 0


def test_hook_allows_warnings_only(repo):
    write(repo / "w.py", "import boto3\ns3 = boto3.client('s3')\nr = s3.list_objects_v2(Bucket='b')\n")
    stage(repo, "w.py")
    result = run_hook(repo)
    assert result.returncode == 0 and "CS-003 [warning]" in result.stdout


def test_hook_scans_staged_content_not_working_tree(repo):
    shutil.copy(ROOT / "examples" / "good_app" / "handler.py", repo / "handler.py")
    stage(repo, "handler.py")
    shutil.copy(BAD, repo / "handler.py")  # unstaged bad edit
    assert run_hook(repo).returncode == 0


def test_hook_respects_waiver(repo):
    shutil.copy(BAD, repo / "handler.py")
    write(repo / ".cloudcostguard.yml", "waivers: [w.yml]\n")
    write(repo / "w.yml", "waivers:\n  - {file: handler.py, rule: '*', reason: documented exception}\n")
    stage(repo, ".")
    result = run_hook(repo)
    assert result.returncode == 0 and "3 waived" in result.stdout


def test_hook_ignores_unchanged_files(repo):
    write(repo / "README.md", "hi\n")
    stage(repo, "README.md")
    assert run_hook(repo).returncode == 0


# -- MCP server -------------------------------------------------------------

def test_mcp_server_scan_and_explain():
    anyio = pytest.importorskip("anyio")
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    async def session_calls():
        params = StdioServerParameters(
            command=str(VENV_BIN / "cloudsmell-mcp"),
            env={**os.environ, "CLOUDSMELL_WORKSPACE": str(ROOT)},
        )
        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                names = [t.name for t in (await s.list_tools()).tools]
                scan_res = await s.call_tool("cloudsmell_scan", {"paths": ["examples/bad_app"]})
                explain_res = await s.call_tool("cloudsmell_explain", {"rule_id": "cs-001"})
                missing_res = await s.call_tool("cloudsmell_scan", {"paths": ["does/not/exist"]})
                return names, *(json.loads(r.content[0].text) for r in (scan_res, explain_res, missing_res))

    names, scan_out, explain_out, missing_out = anyio.run(session_calls)
    assert sorted(names) == ["cloudsmell_analyze", "cloudsmell_explain", "cloudsmell_overview", "cloudsmell_scan",
                             "cloudsmell_verify_fix"]
    assert scan_out["blocking"] is True and len(scan_out["findings"]) == 7
    assert scan_out["findings"][0]["file"].startswith("examples/bad_app/")
    assert explain_out["name"] == "N+1 cloud calls" and explain_out["fix_hint"] and explain_out["risks"]
    assert "path not found" in missing_out["error"]
