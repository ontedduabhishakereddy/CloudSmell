"""Phase 1 step 1.1: benchmark summary used by the CI workflow."""

import json

from bench.ci_summary import main


def report(task="001", passed=True, stable=True, smells=0):
    return {
        "task": task, "title": f"Task {task}", "emulator": "moto",
        "tests": {"pass": passed, "passed": 3 if passed else 1, "failed": 0 if passed else 2, "errors": 0},
        "api_calls": {"total": 5, "runs": [5, 5] if stable else [5, 6], "stable": stable},
        "smells": {"total": smells, "by_rule": {"CS-001": smells} if smells else {}},
    }


def write(tmp_path, *reports):
    paths = []
    for r in reports:
        p = tmp_path / f"task{r['task']}.json"
        p.write_text(json.dumps(r))
        paths.append(str(p))
    return paths


def test_all_pass(tmp_path, capsys):
    md = tmp_path / "summary.md"
    assert main(write(tmp_path, report("001"), report("002")) + ["--expect", "2", "--markdown", str(md)]) == 0
    assert "2/2 tasks pass" in md.read_text()


def test_failures_fail_the_job(tmp_path, capsys):
    paths = write(tmp_path, report("001"), report("002", passed=False), report("003", stable=False), report("004", smells=1))
    assert main(paths) == 1
    out = capsys.readouterr().out
    assert "1/4 tasks pass" in out
    assert "tests failed" in out and "not stable" in out and "1 smells" in out


def test_missing_report_fails_the_job(tmp_path, capsys):
    assert main(write(tmp_path, report("001")) + ["--expect", "2"]) == 1
    assert "1 of 2 tasks produced no report" in capsys.readouterr().out
