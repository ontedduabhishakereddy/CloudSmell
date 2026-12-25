"""Fetch the source files of a GitHub repository for scanning.

The repository is downloaded as a gzip tarball (GitHub's "Download" archive,
or the REST API when a token is set) and read as a stream: only regular files with a supported extension (see
plugins.PLUGINS) are kept, in memory. Nothing is extracted to disk, so paths
and symlinks inside the archive cannot touch the local file system, and git
is not needed.

Public repositories work without credentials; the archive link
(github.com/<owner>/<repo>/archive/<ref>.tar.gz) does not count against the
REST API's 60-requests-per-hour limit. For private repositories, set
GITHUB_TOKEN to a token with read access; the REST API is then used.
"""

from __future__ import annotations

import os
import re
import ssl
import tarfile
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from .engine import EXCLUDED_DIRS
from .config import CONFIG_FILE, WAIVERS_FILE
from .plugins import PLUGINS

PROJECT_FILES = {WAIVERS_FILE, CONFIG_FILE}

API = "https://api.github.com"
WEB = "https://github.com"
TOKEN_ENV = "GITHUB_TOKEN"

MAX_DOWNLOAD_BYTES = 200_000_000  # compressed archive
MAX_FILES = 5_000                 # supported source files kept
MAX_FILE_BYTES = 1_000_000        # per source file
MAX_TOTAL_BYTES = 100_000_000     # all kept source files together
TIMEOUT_SECONDS = 60

_URL = re.compile(
    r"^(?:https?://)?(?:www\.)?github\.com/"
    r"(?P<owner>[A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/"
    r"(?P<repo>[A-Za-z0-9._-]+?)(?:\.git)?"
    r"(?:/tree/(?P<ref>[^/]+)(?:/(?P<sub>.*?))?)?/?$"
)


class GitHubError(Exception):
    """The repository could not be fetched (bad URL, not found, rate limit, too large)."""


@dataclass(frozen=True)
class RepoRef:
    owner: str
    repo: str
    ref: str | None = None      # branch, tag or commit; None = default branch
    subpath: str | None = None  # only scan this folder

    @property
    def label(self) -> str:
        return f"{self.owner}/{self.repo}" + (f"@{self.ref}" if self.ref else "") + (f"/{self.subpath}" if self.subpath else "")


@dataclass
class Fetched:
    repo: RepoRef
    commit: str | None = None                       # short commit SHA from the archive
    files: list[tuple[str, str]] = field(default_factory=list)  # (repo-relative path, content)
    skipped: list[dict] = field(default_factory=list)          # {"path", "reason"}
    truncated: bool = False                                     # MAX_FILES or MAX_TOTAL_BYTES reached


def parse_url(url: str, ref: str | None = None) -> RepoRef | None:
    """RepoRef for https://github.com/owner/repo[.git][/tree/<ref>[/<folder>]], else None.

    A ref given in the URL must not contain '/'; pass such refs with `ref`.
    """
    m = _URL.match(url.strip())
    if not m:
        return None
    sub = (m["sub"] or "").strip("/") or None
    return RepoRef(m["owner"], m["repo"], ref or m["ref"], sub)


def is_github_url(text: str) -> bool:
    return parse_url(text) is not None


def _ssl_context() -> ssl.SSLContext:
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


class _Limited:
    """File-like wrapper that fails once more than `limit` bytes have been read."""

    def __init__(self, raw, limit: int):
        self.raw, self.limit, self.read_bytes = raw, limit, 0

    def read(self, n: int = -1) -> bytes:
        data = self.raw.read(n)
        self.read_bytes += len(data)
        if self.read_bytes > self.limit:
            raise GitHubError(f"repository archive is larger than {self.limit // 1_000_000} MB")
        return data


def archive_url(repo: RepoRef, token: str | None) -> str:
    if token:
        return f"{API}/repos/{repo.owner}/{repo.repo}/tarball" + (f"/{urllib.request.quote(repo.ref, safe='')}" if repo.ref else "")
    return f"{WEB}/{repo.owner}/{repo.repo}/archive/{urllib.request.quote(repo.ref or 'HEAD', safe='/')}.tar.gz"


def _open_archive(repo: RepoRef, token: str | None):
    url = archive_url(repo, token)
    headers = {"User-Agent": "cloudsmell"}
    if token:
        headers.update({"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
                        "Authorization": f"Bearer {token}"})
    try:
        return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=TIMEOUT_SECONDS, context=_ssl_context())
    except urllib.error.HTTPError as e:
        if e.code == 404:
            hint = "" if token else f" (if it is private, set {TOKEN_ENV})"
            what = f"repository or ref not found: {repo.label}"
            raise GitHubError(what + hint) from None
        if e.code in (401, 403, 429):
            raise GitHubError(f"GitHub refused the request (HTTP {e.code}): rate limit or access denied; "
                              f"set {TOKEN_ENV} to a token with read access") from None
        raise GitHubError(f"GitHub returned HTTP {e.code} for {repo.label}") from None
    except urllib.error.URLError as e:
        raise GitHubError(f"cannot reach GitHub: {e.reason}") from None


def _keep(rel: PurePosixPath, repo: RepoRef) -> bool:
    if repo.subpath and not (rel.as_posix() + "/").startswith(repo.subpath + "/"):
        return False
    if rel.as_posix() in PROJECT_FILES:  # waivers and config at the repository root
        return True
    dirs = rel.parts[:-1]
    if any(d in EXCLUDED_DIRS or d.endswith(".egg-info") for d in dirs):
        return False
    return rel.suffix in PLUGINS


def read_archive(fileobj, repo: RepoRef, keep=None) -> Fetched:
    """Read supported source files from a GitHub tarball stream (gzip).

    `keep(repo_relative_path) -> bool` replaces the default filter (supported
    source files under the requested subpath), e.g. to read only workflow files.
    """
    out = Fetched(repo)
    total = 0
    with tarfile.open(fileobj=fileobj, mode="r|gz") as tar:
        for member in tar:
            if out.commit is None and tar.pax_headers.get("comment"):
                out.commit = tar.pax_headers["comment"][:7]  # git archive records the commit ID
            parts = PurePosixPath(member.name).parts
            if len(parts) < 2:
                if out.commit is None and parts:
                    out.commit = parts[0].rsplit("-", 1)[-1]  # owner-repo-<sha>
                continue
            if out.commit is None:
                out.commit = parts[0].rsplit("-", 1)[-1]
            rel = PurePosixPath(*parts[1:])
            wanted = keep(rel.as_posix()) if keep else _keep(rel, repo)
            if not member.isfile() or not wanted:
                continue
            path = rel.as_posix()
            if member.size > MAX_FILE_BYTES:
                out.skipped.append({"path": path, "reason": f"file larger than {MAX_FILE_BYTES // 1000} KB"})
                continue
            if len(out.files) >= MAX_FILES or total + member.size > MAX_TOTAL_BYTES:
                out.truncated = True
                break
            data = tar.extractfile(member).read()
            try:
                out.files.append((path, data.decode("utf-8")))
            except UnicodeDecodeError:
                out.skipped.append({"path": path, "reason": "not UTF-8 text"})
                continue
            total += member.size
    return out


@dataclass
class RepoInfo:
    full_name: str
    default_branch: str
    fork: bool
    private: bool
    parent: str | None = None                 # "owner/repo" this fork was made from
    parent_default_branch: str | None = None


def repo_info(repo: RepoRef, token: str | None = None) -> RepoInfo | None:
    """Fork status and default branches from the GitHub REST API, or None if
    GitHub cannot be asked right now (rate limit, network). Best effort: a scan
    does not depend on it; raising a pull request later does."""
    import json

    token = token if token is not None else os.environ.get(TOKEN_ENV) or None
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "cloudsmell", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(f"{API}/repos/{repo.owner}/{repo.repo}", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15, context=_ssl_context()) as resp:
            data = json.load(resp)
    except (urllib.error.URLError, OSError, ValueError):
        return None
    parent = data.get("parent") or {}
    return RepoInfo(
        full_name=data["full_name"],
        default_branch=data["default_branch"],
        fork=bool(data.get("fork")),
        private=bool(data.get("private")),
        parent=parent.get("full_name"),
        parent_default_branch=parent.get("default_branch"),
    )


def fetch(repo: RepoRef, token: str | None = None, keep=None) -> Fetched:
    """Download the repository archive and return its supported source files
    (or the files `keep` selects; see read_archive)."""
    token = token if token is not None else os.environ.get(TOKEN_ENV) or None
    with _open_archive(repo, token) as resp:
        try:
            return read_archive(_Limited(resp, MAX_DOWNLOAD_BYTES), repo, keep)
        except tarfile.TarError as e:
            raise GitHubError(f"could not read the repository archive: {e}") from None
