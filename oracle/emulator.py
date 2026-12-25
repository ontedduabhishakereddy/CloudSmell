"""Start and stop the local cloud emulator used by benchmark tasks.

Two backends speak the same AWS HTTP API, so tasks and tests are identical:
  localstack  LocalStack in Docker, from the task's emulator/docker-compose.yml
  moto        moto server as a local subprocess (no Docker needed)
  auto        localstack if the Docker daemon is running and LOCALSTACK_AUTH_TOKEN
              is set (current LocalStack images refuse to start without it), else moto
Or pass an endpoint URL to use an emulator that is already running.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

LOCALSTACK_URL = "http://localhost:4566"
LOCALSTACK_TOKEN_ENV = "LOCALSTACK_AUTH_TOKEN"


def docker_running() -> bool:
    """True if the docker CLI is installed and its daemon answers."""
    if not shutil.which("docker"):
        return False
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=10).returncode == 0
    except (subprocess.TimeoutExpired, OSError):
        return False


def localstack_problem() -> str | None:
    """Why LocalStack cannot be used here, or None if it can."""
    if not docker_running():
        return "the Docker daemon is not running"
    if not os.environ.get(LOCALSTACK_TOKEN_ENV):
        return f"{LOCALSTACK_TOKEN_ENV} is not set (free token from https://app.localstack.cloud)"
    return None


def _wait_http(url: str, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2):
                return
        except Exception:
            time.sleep(0.3)
    raise RuntimeError(f"emulator did not become ready at {url} within {timeout:.0f}s")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Emulator:
    def __init__(self, kind: str = "auto", task_dir: Path | None = None, endpoint: str | None = None):
        if endpoint:
            kind = "external"
        elif kind == "auto":
            kind = "localstack" if localstack_problem() is None else "moto"
        self.kind = kind
        self.task_dir = task_dir
        self.endpoint = endpoint
        self._proc: subprocess.Popen | None = None

    def env(self) -> dict[str, str]:
        """Environment variables that point boto3 at the emulator."""
        env = {
            "AWS_ENDPOINT_URL": self.endpoint,
            "AWS_ACCESS_KEY_ID": "test",
            "AWS_SECRET_ACCESS_KEY": "test",
            "AWS_DEFAULT_REGION": "us-east-1",
        }
        if self.kind == "localstack":
            # LocalStack hostname that supports virtual-host style S3 bucket addressing.
            env["AWS_ENDPOINT_URL_S3"] = "http://s3.localhost.localstack.cloud:4566"
        return env

    def start(self) -> "Emulator":
        if self.kind == "external":
            return self
        if self.kind == "moto":
            port = _free_port()
            self._proc = subprocess.Popen(
                [sys.executable, "-m", "moto.server", "-H", "127.0.0.1", "-p", str(port)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            self.endpoint = f"http://127.0.0.1:{port}"
            _wait_http(f"{self.endpoint}/moto-api/", timeout=30)
        elif self.kind == "localstack":
            problem = localstack_problem()
            if problem:
                raise RuntimeError(f"cannot start LocalStack: {problem}. Use --emulator moto instead.")
            compose = self._compose_file()
            up = subprocess.run(["docker", "compose", "-f", str(compose), "up", "-d", "--wait"], capture_output=True, text=True)
            if up.returncode != 0:
                logs = subprocess.run(["docker", "compose", "-f", str(compose), "logs", "--tail", "15"],
                                      capture_output=True, text=True).stdout
                subprocess.run(["docker", "compose", "-f", str(compose), "down"], capture_output=True)
                raise RuntimeError(f"LocalStack did not start:\n{up.stderr.strip()}\n{logs.strip()}")
            self.endpoint = LOCALSTACK_URL
            _wait_http(f"{self.endpoint}/_localstack/health", timeout=120)
        else:
            raise ValueError(f"unknown emulator: {self.kind}")
        return self

    def stop(self) -> None:
        if self._proc:
            self._proc.terminate()
            self._proc.wait(timeout=10)
            self._proc = None
        elif self.kind == "localstack":
            subprocess.run(["docker", "compose", "-f", str(self._compose_file()), "down"], check=False)

    def _compose_file(self) -> Path:
        if not self.task_dir:
            raise ValueError("localstack needs a task directory with emulator/docker-compose.yml")
        return self.task_dir / "emulator" / "docker-compose.yml"

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()
