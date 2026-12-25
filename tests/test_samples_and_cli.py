"""End-to-end: the known-bad / known-good sample apps and the CLI contract."""

import json
import re
from pathlib import Path

import pytest

from cloudsmell_polyglot.cli import main
from cloudsmell_polyglot.engine import scan

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def _marked_smells(app: Path):
    """(file name, line, rule) for every '# smell: CS-xxx' marker in the sample."""
    marked = set()
    for f in app.glob("*.py"):
        for i, line in enumerate(f.read_text().splitlines(), 1):
            m = re.search(r"# smell: (CS-\d{3})", line)
            if m:
                marked.add((f.name, i, m.group(1)))
    return marked


def test_bad_app_findings_match_markers():
    found = {(Path(f.file).name, f.line, f.rule_id) for f in scan([str(EXAMPLES / "bad_app")])}
    assert found == _marked_smells(EXAMPLES / "bad_app")


def test_bad_app_contains_cs001():
    assert any(f.rule_id == "CS-001" for f in scan([str(EXAMPLES / "bad_app")]))


def test_good_app_is_clean():
    assert scan([str(EXAMPLES / "good_app")]) == []


def test_cli_exit_code_1_on_errors(capsys):
    assert main(["scan", str(EXAMPLES / "bad_app")]) == 1
    out = json.loads(capsys.readouterr().out)
    assert set(out) == {"findings"}
    assert set(out["findings"][0]) == {"rule_id", "file", "line", "message", "severity"}


def test_cli_exit_code_0_when_clean(capsys):
    assert main(["scan", str(EXAMPLES / "good_app")]) == 0
    assert json.loads(capsys.readouterr().out) == {"findings": []}


def test_cli_exit_code_0_on_warnings_only(tmp_path, capsys):
    (tmp_path / "w.py").write_text(
        "import boto3\ns3 = boto3.client('s3')\nresp = s3.list_objects_v2(Bucket='b')\n"
    )
    assert main(["scan", str(tmp_path)]) == 0
    [f] = json.loads(capsys.readouterr().out)["findings"]
    assert (f["rule_id"], f["severity"]) == ("CS-003", "warning")


def test_cli_text_format(capsys):
    main(["scan", str(EXAMPLES / "bad_app"), "--format", "text"])
    assert "CS-001 [error] S3 put_object called inside for-loop" in capsys.readouterr().out


def test_cli_missing_path_is_usage_error():
    with pytest.raises(SystemExit) as e:
        main(["scan", "does/not/exist"])
    assert e.value.code == 2


def test_syntax_error_file_is_skipped(tmp_path, capsys):
    (tmp_path / "broken.py").write_text("import boto3\ndef (:\n")
    assert main(["scan", str(tmp_path)]) == 0
    assert "skipped" in capsys.readouterr().err
