"""Phase 2 + 3 API: benchmark tasks, runs, oracle, LLM fixer, model runs, leaderboard.

Everything here wraps the existing bench runner and oracle; no benchmark or
oracle logic is reimplemented. Solutions (including the built-in golden and
naive ones) are always copied to a temporary directory first, so nothing in
the repository is ever modified.

Note: running a benchmark executes the solution's code (that is what a
benchmark is). The server binds to 127.0.0.1 by default for that reason.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

import yaml
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from bench.runner.cli import TASKS_DIR, build_report, generate_solution, leaderboard, smell_summary
from cloudsmell_polyglot.config import load_config
from cloudsmell_polyglot.engine import scan
from oracle.emulator import Emulator, localstack_problem
from oracle.fixer import FIXABLE_RULES, fix_file
from oracle.harness import run_tests_and_count_calls
from oracle.llm import LLMError, make_llm
from oracle.oracle import decide

from .jobs import Job, JobFailed, jobs

ROOT = Path(__file__).resolve().parents[1]
NAIVE_DIR = ROOT / "tests" / "fixtures" / "naive"
DATA_DIR = Path(os.environ.get("CCG_DATA_DIR", ROOT / ".ccg-data"))
MODEL_RUNS_DIR = DATA_DIR / "model-runs"
MAX_CODE_BYTES = 500_000
MODEL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")

router = APIRouter(prefix="/api")


# ---------- helpers ----------

def _task_dirs() -> list[Path]:
    return sorted(p for p in TASKS_DIR.iterdir() if (p / "metadata.yaml").is_file())


def _task_dir(task_id: str) -> Path:
    tid = task_id.removeprefix("task").zfill(3)
    if not re.fullmatch(r"\d{3}", tid):
        raise HTTPException(404, f"unknown task: {task_id}")
    path = TASKS_DIR / f"task{tid}"
    if not (path / "metadata.yaml").is_file():
        raise HTTPException(404, f"unknown task: {task_id}")
    return path


def _meta(task_dir: Path) -> dict:
    return yaml.safe_load((task_dir / "metadata.yaml").read_text())


def _read(p: Path) -> str | None:
    return p.read_text(encoding="utf-8") if p.is_file() else None


SolutionKind = Literal["golden", "naive", "starter", "custom"]
SOLUTION_LABELS = {"golden": "Golden solution", "naive": "Naive solution", "starter": "Starter code", "custom": "Your code"}


class SolutionRef(BaseModel):
    kind: SolutionKind
    code: str | None = None


def _solution_source(task_dir: Path, ref: SolutionRef) -> Path | None:
    return {
        "golden": task_dir / "golden",
        "naive": NAIVE_DIR / task_dir.name,
        "starter": task_dir / "starter",
    }.get(ref.kind)


def _validate_ref(task_dir: Path, ref: SolutionRef) -> None:
    if ref.kind == "custom":
        if not ref.code or not ref.code.strip():
            raise HTTPException(422, "custom solution needs code")
        if len(ref.code.encode()) > MAX_CODE_BYTES:
            raise HTTPException(413, f"code too large (max {MAX_CODE_BYTES // 1000} KB)")
    else:
        src = _solution_source(task_dir, ref)
        if not src or not (src / "handler.py").is_file():
            raise HTTPException(404, f"task {task_dir.name} has no {ref.kind} solution")


@contextmanager
def _materialise(task_dir: Path, ref: SolutionRef):
    """Copy a solution into a fresh temporary directory and yield it."""
    with tempfile.TemporaryDirectory(prefix="ccg-solution-") as tmp:
        work = Path(tmp, "solution")
        if ref.kind == "custom":
            work.mkdir()
            (work / "handler.py").write_text(ref.code or "", encoding="utf-8")
        else:
            shutil.copytree(_solution_source(task_dir, ref), work, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        yield work


_ls_cache: tuple[float, str | None] = (0.0, None)


def _localstack_problem() -> str | None:
    """Cached for 30s: checking Docker takes a moment."""
    global _ls_cache
    if time.monotonic() - _ls_cache[0] > 30:
        _ls_cache = (time.monotonic(), localstack_problem())
    return _ls_cache[1]


EmulatorChoice = Literal["auto", "moto", "localstack"]


def _emulator_kind(choice: EmulatorChoice) -> str:
    cfg = load_config(ROOT)
    if cfg.endpoint:
        return "external"
    problem = _localstack_problem()
    if choice == "auto":
        return "moto" if problem else "localstack"
    if choice == "localstack" and problem:
        raise HTTPException(409, f"LocalStack is not available: {problem}. Use moto instead.")
    return choice


def _emulator(kind: str, task_dir: Path) -> Emulator:
    cfg = load_config(ROOT)
    return Emulator(kind, task_dir, cfg.endpoint)


def _label_report(report: dict, label: str) -> dict:
    report["solution"] = label
    for f in report.get("smells", {}).get("findings", []):
        f["file"] = Path(f["file"]).name
    return report


def _llm_status() -> dict:
    cfg = load_config(ROOT).llm
    return {
        "provider": cfg.provider,
        "model": cfg.model,
        "base_url": cfg.base_url,
        "api_key_env": cfg.api_key_env,
        "key_set": bool(os.environ.get(cfg.api_key_env)),
        "max_attempts": cfg.max_attempts,
    }


def _make_llm(model: str | None):
    cfg = load_config(ROOT).llm
    try:
        return make_llm(cfg, model)
    except LLMError as e:
        raise HTTPException(409, str(e))


def _safe_name(model: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "__", model)


# ---------- read-only endpoints ----------

@router.get("/tasks")
def list_tasks() -> dict:
    out = []
    for d in _task_dirs():
        m = _meta(d)
        out.append({
            "id": m["id"], "title": m["title"], "language": m.get("language"), "cloud": m.get("cloud"),
            "services": m.get("services") or [], "smells": m.get("smells") or [],
            "solutions": [k for k in ("golden", "naive", "starter") if _solution_source(d, SolutionRef(kind=k)) and (_solution_source(d, SolutionRef(kind=k)) / "handler.py").is_file()],
        })
    return {"tasks": out}


@router.get("/tasks/{task_id}")
def get_task(task_id: str) -> dict:
    d = _task_dir(task_id)
    m = _meta(d)
    tests = {p.name: p.read_text(encoding="utf-8") for p in sorted((d / "tests").glob("*.py"))}
    return {
        "id": m["id"], "title": m["title"], "metadata": m,
        "metadata_yaml": (d / "metadata.yaml").read_text(encoding="utf-8"),
        "prompt": _read(d / "prompt.md"),
        "files": {
            "starter": _read(d / "starter" / "handler.py"),
            "golden": _read(d / "golden" / "handler.py"),
            "naive": _read(NAIVE_DIR / d.name / "handler.py"),
            "emulator": _read(d / "emulator" / "docker-compose.yml"),
        },
        "tests": tests,
    }


@router.get("/emulators")
def emulators() -> dict:
    cfg = load_config(ROOT)
    problem = _localstack_problem()
    return {
        "default": "external" if cfg.endpoint else ("moto" if problem else "localstack"),
        "external_endpoint": cfg.endpoint,
        "options": [
            {"id": "moto", "available": True, "note": "Local moto server, no Docker needed"},
            {"id": "localstack", "available": problem is None,
             "note": "LocalStack in Docker" if problem is None else f"Unavailable: {problem}"},
        ],
    }


@router.get("/llm")
def llm_status() -> dict:
    return _llm_status()


@router.get("/jobs")
def list_jobs(kind: str | None = None) -> dict:
    return {"jobs": [j.to_dict(include_result=False) for j in jobs.list(kind)]}


@router.get("/jobs/{job_id}")
def get_job(job_id: str) -> dict:
    job = jobs.get(job_id)
    if job is None:
        from .fix_routes import load_result  # fix results are also saved to disk

        saved = load_result(job_id, include_failed=True)
        if saved is not None:
            return {"id": job_id, "kind": "autofix", "title": f"Fix all · {saved.get('label') or 'saved result'}",
                    "params": {"label": saved.get("label"), "model": saved.get("model")}, "status": "failed" if saved.get("job_error") else "done",
                    "created": None, "started": None, "finished": None,
                    "log": [{"at": "", "message": "Loaded the saved result (the server was restarted)"}],
                    "error": saved.get("job_error"), "elapsed_seconds": None, "result": None if saved.get("job_error") else saved}
        raise HTTPException(404, "unknown job (jobs are kept in memory and are lost when the server restarts)")
    return job.to_dict()


# ---------- benchmark run (Phase 2) ----------

class RunRequest(BaseModel):
    task: str
    solution: SolutionRef
    repeat: int = Field(1, ge=1, le=5)
    emulator: EmulatorChoice = "auto"


@router.post("/jobs/run", status_code=202)
def start_run(req: RunRequest) -> dict:
    d = _task_dir(req.task)
    _validate_ref(d, req.solution)
    kind = _emulator_kind(req.emulator)
    label = SOLUTION_LABELS[req.solution.kind]

    def work(job: Job):
        with _materialise(d, req.solution) as sol:
            job.info(f"Starting {kind} emulator")
            with _emulator(kind, d) as emu:
                job.info(f"Running task {d.name} tests{f' {req.repeat} times' if req.repeat > 1 else ''} and counting API calls")
                report = build_report(d, sol, emu, req.repeat)
            job.info("Scanning the solution for cloud smells")
            return _label_report(report, label)

    job = jobs.submit("run", f"Task {d.name.removeprefix('task')} · {label}",
                      {"task": d.name.removeprefix("task"), "solution": req.solution.kind, "repeat": req.repeat, "emulator": kind}, work)
    return job.to_dict()


# ---------- oracle (Phase 2) ----------

class OracleRequest(BaseModel):
    task: str
    before: SolutionRef
    after: SolutionRef
    emulator: EmulatorChoice = "auto"


@router.post("/jobs/oracle", status_code=202)
def start_oracle(req: OracleRequest) -> dict:
    d = _task_dir(req.task)
    _validate_ref(d, req.before)
    _validate_ref(d, req.after)
    kind = _emulator_kind(req.emulator)

    def work(job: Job):
        with _materialise(d, req.before) as before_dir, _materialise(d, req.after) as after_dir:
            job.info(f"Starting {kind} emulator")
            with _emulator(kind, d) as emu:
                job.info(f"Running tests on BEFORE ({SOLUTION_LABELS[req.before.kind]})")
                before = run_tests_and_count_calls(d, before_dir, emu)
                job.info(f"Running tests on AFTER ({SOLUTION_LABELS[req.after.kind]})")
                after = run_tests_and_count_calls(d, after_dir, emu)
            accept, reason = decide(before, after)
            return {
                "task": d.name.removeprefix("task"), "emulator": kind, "accept": accept, "reason": reason,
                "before": {"label": SOLUTION_LABELS[req.before.kind], **before.to_dict(include_output=not before.tests_pass),
                           "smells": smell_summary(before_dir)["by_rule"]},
                "after": {"label": SOLUTION_LABELS[req.after.kind], **after.to_dict(include_output=not after.tests_pass),
                          "smells": smell_summary(after_dir)["by_rule"]},
            }

    job = jobs.submit("oracle", f"Task {d.name.removeprefix('task')} · {SOLUTION_LABELS[req.before.kind]} → {SOLUTION_LABELS[req.after.kind]}",
                      {"task": d.name.removeprefix("task"), "before": req.before.kind, "after": req.after.kind, "emulator": kind}, work)
    return job.to_dict()


# ---------- fixer (Phase 3) ----------

class FixRequest(BaseModel):
    task: str
    solution: SolutionRef
    model: str | None = None
    max_attempts: int | None = Field(None, ge=1, le=5)
    emulator: EmulatorChoice = "auto"


@router.post("/jobs/fix", status_code=202)
def start_fix(req: FixRequest) -> dict:
    d = _task_dir(req.task)
    _validate_ref(d, req.solution)
    if req.model and not MODEL_ID.match(req.model):
        raise HTTPException(422, "invalid model ID")
    kind = _emulator_kind(req.emulator)
    llm = _make_llm(req.model)
    status = _llm_status()
    model = req.model or status["model"]
    attempts = req.max_attempts or status["max_attempts"]

    def work(job: Job):
        calls = {"n": 0}

        def logged_llm(system: str, prompt: str) -> str:
            calls["n"] += 1
            job.info(f"Asking {model} for a rewrite (request {calls['n']})")
            out = llm(system, prompt)
            job.info("Got a rewrite; checking it with the oracle")
            return out

        with _materialise(d, req.solution) as sol:
            file_path = sol / "handler.py"
            original = file_path.read_text(encoding="utf-8")
            findings = scan([str(file_path)])
            fixable = [f for f in findings if f.rule_id in FIXABLE_RULES]
            job.info(f"Found {len(findings)} smell(s), {len(fixable)} fixable ({', '.join(FIXABLE_RULES)})")
            job.info(f"Starting {kind} emulator and measuring the original")
            with _emulator(kind, d) as emu:
                result = fix_file(file_path, findings, d, emu, logged_llm, attempts)
            out = {"task": d.name.removeprefix("task"), "model": model, "emulator": kind,
                   "solution": SOLUTION_LABELS[req.solution.kind], **result.to_dict(),
                   "original_source": original, "fixed_source": result.fixed_source,
                   "all_findings": [{**f.to_dict(), "file": "handler.py"} for f in findings]}
            out["file"] = "handler.py"
            for f in out["findings"]:
                f["file"] = "handler.py"
            job.info("Accepted by the oracle" if result.accepted else f"Not accepted: {result.reason}")
            return out

    job = jobs.submit("fix", f"Fix task {d.name.removeprefix('task')} · {SOLUTION_LABELS[req.solution.kind]}",
                      {"task": d.name.removeprefix("task"), "solution": req.solution.kind, "model": model,
                       "max_attempts": attempts, "emulator": kind}, work)
    return job.to_dict()


# ---------- model runs + leaderboard (Phase 3, step 0.5) ----------

class ModelRunRequest(BaseModel):
    model: str
    tasks: list[str] = Field(min_length=1, max_length=50)
    emulator: EmulatorChoice = "auto"


@router.post("/jobs/model-run", status_code=202)
def start_model_run(req: ModelRunRequest) -> dict:
    if not MODEL_ID.match(req.model):
        raise HTTPException(422, "invalid model ID")
    dirs = [_task_dir(t) for t in dict.fromkeys(req.tasks)]
    kind = _emulator_kind(req.emulator)
    llm = _make_llm(req.model)

    def work(job: Job):
        reports, errors = [], []
        out_dir = MODEL_RUNS_DIR / _safe_name(req.model)
        out_dir.mkdir(parents=True, exist_ok=True)
        for d in dirs:
            tid = d.name.removeprefix("task")
            job.info(f"Task {tid}: asking {req.model} to write handler.py")
            try:
                with tempfile.TemporaryDirectory(prefix="ccg-gen-") as tmp:
                    sol = generate_solution(d, llm, Path(tmp, d.name))
                    code = (sol / "handler.py").read_text(encoding="utf-8")
                    job.info(f"Task {tid}: running tests on {kind}")
                    with _emulator(kind, d) as emu:
                        report = build_report(d, sol, emu, 1)
            except LLMError as e:
                errors.append({"task": tid, "error": str(e)})
                job.info(f"Task {tid}: LLM error, stopping: {e}")
                break
            report = {"model": req.model, **_label_report(report, f"{req.model} (generated)"), "code": code}
            (out_dir / f"task{tid}.json").write_text(json.dumps(report, indent=2) + "\n")
            reports.append(report)
            job.info(f"Task {tid}: tests {'pass' if report['tests']['pass'] else 'fail'}, "
                     f"{report['api_calls']['total']} API calls, {report['smells']['total']} smell(s)")
        if not reports and errors:
            raise JobFailed(errors[0]["error"])
        return {"model": req.model, "reports": reports, "errors": errors}

    job = jobs.submit("model-run", f"{req.model} on {len(dirs)} task(s)",
                      {"model": req.model, "tasks": [d.name.removeprefix("task") for d in dirs], "emulator": kind}, work)
    return job.to_dict()


def _model_reports() -> list[dict]:
    if not MODEL_RUNS_DIR.is_dir():
        return []
    reports = []
    for p in sorted(MODEL_RUNS_DIR.glob("*/task*.json")):
        try:
            reports.append(json.loads(p.read_text()))
        except (OSError, json.JSONDecodeError):
            continue
    return reports


@router.get("/leaderboard")
def get_leaderboard() -> dict:
    reports = _model_reports()
    board = leaderboard(reports) if reports else {"generated": None, "models": []}
    board["tasks"] = [t["id"] for t in list_tasks()["tasks"]]
    return board


@router.get("/model-runs/{model:path}/{task_id}")
def get_model_run(model: str, task_id: str) -> dict:
    p = MODEL_RUNS_DIR / _safe_name(model) / f"task{task_id.removeprefix('task').zfill(3)}.json"
    if not p.is_file():
        raise HTTPException(404, "no saved run for that model and task")
    return json.loads(p.read_text())
