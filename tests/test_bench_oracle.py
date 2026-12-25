"""Phase 2: benchmark tasks, call counting, runner report and oracle.

These run the real task tests against a moto emulator (no Docker needed).
"""

import json
from pathlib import Path

import pytest
import yaml

from bench.runner.cli import main as bench_main
from cloudsmell_polyglot.engine import scan
from oracle.emulator import Emulator
from oracle.harness import RunResult, run_tests_and_count_calls
from oracle.oracle import decide, evaluate

ROOT = Path(__file__).resolve().parents[1]
TASKS = ROOT / "bench" / "tasks"
NAIVE = ROOT / "tests" / "fixtures" / "naive"
TASK_IDS = [f"{i:03d}" for i in range(1, 26)]
# Naive solutions of these tasks read only the first page of results, so they
# fail the tests; the others pass but make many more API calls.
NAIVE_FAILS = {"002", "005", "009", "012", "015", "018", "020", "021", "022"}


@pytest.fixture(scope="module")
def emulator():
    with Emulator("moto") as emu:
        yield emu


def task(t):
    return TASKS / f"task{t}"


# -- task structure -------------------------------------------------------

@pytest.mark.parametrize("t", TASK_IDS)
def test_task_folder_structure(t):
    d = task(t)
    for name in ["prompt.md", "metadata.yaml", "starter/handler.py", "golden/handler.py",
                 "emulator/docker-compose.yml"]:
        assert (d / name).is_file(), name
    assert list((d / "tests").glob("test_*.py"))


# -- golden solutions -------------------------------------------------------

def test_benchmark_has_all_tasks():
    assert sorted(p.name for p in TASKS.iterdir() if (p / "metadata.yaml").is_file()) == [f"task{t}" for t in TASK_IDS]


@pytest.mark.parametrize("t", TASK_IDS)
def test_metadata_matches_task(t):
    meta = yaml.safe_load((task(t) / "metadata.yaml").read_text())
    assert meta["id"] == t
    assert (task(t) / "prompt.md").read_text().startswith(f"# Task {t}: {meta['title']}")
    assert meta["language"] == "python" and meta["cloud"] == "aws"
    assert set(meta["smells"]) <= {"CS-001", "CS-003", "CS-004"}


@pytest.mark.parametrize("t", TASK_IDS)
def test_golden_passes_and_is_smell_free(t, emulator):
    result = run_tests_and_count_calls(task(t), task(t) / "golden", emulator)
    assert result.tests_pass, result.output
    assert result.call_count > 0
    assert scan([str(task(t) / "golden")]) == []


@pytest.mark.parametrize("t", TASK_IDS)
def test_naive_solution_has_task_smells(t):
    # Each naive solution has at least one smell, and only smells the task targets.
    rules = {f.rule_id for f in scan([str(NAIVE / f"task{t}")])}
    meta = yaml.safe_load((task(t) / "metadata.yaml").read_text())
    assert rules and rules <= set(meta["smells"])


@pytest.mark.parametrize("t", TASK_IDS)
def test_call_count_is_stable(t, emulator):
    runs = [run_tests_and_count_calls(task(t), task(t) / "golden", emulator) for _ in range(3)]
    assert len({json.dumps(r.calls_by_operation) for r in runs}) == 1


@pytest.mark.parametrize("t", TASK_IDS)
def test_starter_fails_tests(t, emulator):
    result = run_tests_and_count_calls(task(t), task(t) / "starter", emulator)
    assert not result.tests_pass
    assert result.call_count == 0


# -- call counting ----------------------------------------------------------

def test_counts_only_solution_calls(emulator):
    # Test setup seeds 285 items with batch writes and creates tables; none of
    # those calls are made by the solution, so only BatchGetItem is counted.
    result = run_tests_and_count_calls(task("001"), task("001") / "golden", emulator)
    assert set(result.calls_by_operation) == {"dynamodb.BatchGetItem"}


@pytest.mark.parametrize("t", sorted(set(TASK_IDS) - NAIVE_FAILS))
def test_naive_solutions_make_more_calls(t, emulator):
    golden = run_tests_and_count_calls(task(t), task(t) / "golden", emulator)
    naive = run_tests_and_count_calls(task(t), NAIVE / f"task{t}", emulator)
    assert naive.tests_pass, naive.output
    assert naive.call_count > golden.call_count * 5


@pytest.mark.parametrize("t", sorted(NAIVE_FAILS))
def test_unpaginated_naive_solution_fails(t, emulator):
    result = run_tests_and_count_calls(task(t), NAIVE / f"task{t}", emulator)
    assert not result.tests_pass
    assert result.failed == 1


def test_broken_solution_is_reported_as_failure(tmp_path, emulator):
    (tmp_path / "handler.py").write_text("def lambda_handler(event, context):\n    return (\n")
    result = run_tests_and_count_calls(task("001"), tmp_path, emulator)
    assert not result.tests_pass


# -- oracle -----------------------------------------------------------------

def _r(passed: bool, calls: int) -> RunResult:
    return RunResult(tests_pass=passed, passed=1, failed=0 if passed else 1, errors=0, call_count=calls)


@pytest.mark.parametrize("before,after,accept", [
    (_r(True, 10), _r(True, 3), True),    # fewer calls, tests pass
    (_r(False, 10), _r(True, 3), True),   # fixes tests too
    (_r(True, 10), _r(True, 10), False),  # same number of calls
    (_r(True, 10), _r(True, 12), False),  # more calls
    (_r(True, 10), _r(False, 1), False),  # tests fail after
])
def test_decide(before, after, accept):
    assert decide(before, after)[0] is accept


def test_oracle_accepts_batched_fix(emulator):
    verdict = evaluate(task("001"), NAIVE / "task001", task("001") / "golden", emulator)
    assert verdict.accept, verdict.reason
    assert verdict.after.call_count < verdict.before.call_count


def test_oracle_rejects_regression(emulator):
    verdict = evaluate(task("003"), task("003") / "golden", NAIVE / "task003", emulator)
    assert not verdict.accept


# -- runner CLI -------------------------------------------------------------

def test_runner_one_command_report(tmp_path, emulator):
    out = tmp_path / "report.json"
    code = bench_main(["run", "--task", "001", "--solution", str(task("001") / "golden"),
                       "--endpoint", emulator.endpoint, "--out", str(out)])
    assert code == 0
    report = json.loads(out.read_text())
    assert report["task"] == "001"
    assert report["tests"]["pass"] is True
    assert report["api_calls"]["total"] > 0
    assert report["smells"]["total"] == 0
    assert set(report["timing"]) == {"test_seconds", "total_seconds"}


def test_runner_reports_smells_and_failures(tmp_path, emulator):
    out = tmp_path / "report.json"
    code = bench_main(["run", "--task", "002", "--solution", str(NAIVE / "task002"),
                       "--endpoint", emulator.endpoint, "--out", str(out)])
    report = json.loads(out.read_text())
    assert code == 1
    assert report["tests"]["pass"] is False
    assert report["smells"]["by_rule"] == {"CS-003": 1}


def test_runner_repeat_reports_stability(tmp_path, emulator):
    out = tmp_path / "report.json"
    bench_main(["run", "--task", "003", "--solution", str(task("003") / "golden"),
                "--endpoint", emulator.endpoint, "--repeat", "2", "--out", str(out)])
    calls = json.loads(out.read_text())["api_calls"]
    assert calls["stable"] is True and len(calls["runs"]) == 2


def test_oracle_cli(tmp_path, emulator):
    out = tmp_path / "verdict.json"
    code = bench_main(["oracle", "--task", "003", "--before", str(NAIVE / "task003"),
                       "--after", str(task("003") / "golden"), "--endpoint", emulator.endpoint,
                       "--out", str(out)])
    verdict = json.loads(out.read_text())
    assert code == 0 and verdict["accept"] is True
    assert verdict["before"]["smells"] == {"CS-001": 1, "CS-004": 1}
    assert verdict["after"]["smells"] == {}


def test_auto_emulator_needs_docker_and_localstack_token(monkeypatch):
    import oracle.emulator as em

    monkeypatch.setattr(em, "docker_running", lambda: True)
    monkeypatch.delenv("LOCALSTACK_AUTH_TOKEN", raising=False)
    assert "LOCALSTACK_AUTH_TOKEN" in em.localstack_problem()
    assert em.Emulator("auto").kind == "moto"
    with pytest.raises(RuntimeError, match="LOCALSTACK_AUTH_TOKEN"):
        em.Emulator("localstack").start()

    monkeypatch.setenv("LOCALSTACK_AUTH_TOKEN", "ls-test")
    assert em.localstack_problem() is None and em.Emulator("auto").kind == "localstack"

    monkeypatch.setattr(em, "docker_running", lambda: False)
    assert em.Emulator("auto").kind == "moto"
