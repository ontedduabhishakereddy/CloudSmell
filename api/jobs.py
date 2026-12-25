"""In-process background jobs for long-running work (benchmark runs, oracle, fixer).

Jobs run one at a time on a single worker thread: each starts its own
emulator, and running them in parallel would only compete for CPU and make
timings noisy. State lives in memory; finished model-run reports are also
written to disk (see bench_routes) so the leaderboard survives restarts.
"""

from __future__ import annotations

import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

MAX_JOBS_KEPT = 100


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class JobFailed(Exception):
    """An expected failure with a message meant for the user (no traceback)."""


@dataclass
class Job:
    id: str
    kind: str
    title: str
    params: dict
    status: str = "queued"  # queued | running | done | failed
    created: str = field(default_factory=_now)
    started: str | None = None
    finished: str | None = None
    log: list[dict] = field(default_factory=list)
    result: Any = None
    error: str | None = None
    _t0: float = 0.0

    def info(self, message: str) -> None:
        self.log.append({"at": _now(), "message": message})

    def to_dict(self, include_result: bool = True) -> dict:
        d = {
            "id": self.id, "kind": self.kind, "title": self.title, "params": self.params,
            "status": self.status, "created": self.created, "started": self.started,
            "finished": self.finished, "log": self.log, "error": self.error,
            "elapsed_seconds": round(time.monotonic() - self._t0, 1) if self._t0 and not self.finished else None,
        }
        if include_result:
            d["result"] = self.result
        return d


class JobManager:
    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ccg-job")

    def submit(self, kind: str, title: str, params: dict, fn: Callable[[Job], Any]) -> Job:
        job = Job(id=uuid.uuid4().hex[:12], kind=kind, title=title, params=params)
        with self._lock:
            self._jobs[job.id] = job
            if len(self._jobs) > MAX_JOBS_KEPT:
                for old in [j for j in self._jobs.values() if j.status in ("done", "failed")][: len(self._jobs) - MAX_JOBS_KEPT]:
                    self._jobs.pop(old.id, None)
        self._pool.submit(self._run, job, fn)
        return job

    def _run(self, job: Job, fn: Callable[[Job], Any]) -> None:
        job.status, job.started, job._t0 = "running", _now(), time.monotonic()
        try:
            job.result = fn(job)
            job.status = "done"
        except JobFailed as e:
            job.status, job.error = "failed", str(e)
        except Exception as e:  # unexpected: keep the traceback tail for debugging
            job.status = "failed"
            job.error = f"{type(e).__name__}: {e}"
            job.info(traceback.format_exc()[-1500:])
        finally:
            job.finished = _now()
            if job.kind == "autofix" and job.status == "failed":
                from .fix_routes import save_result
                save_result(job.id, {"done": False, "job_error": job.error})

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def list(self, kind: str | None = None) -> list[Job]:
        jobs = [j for j in self._jobs.values() if kind is None or j.kind == kind]
        return sorted(jobs, key=lambda j: j.created, reverse=True)


jobs = JobManager()
