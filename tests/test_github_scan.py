"""Scanning a GitHub repository by URL (CLI and web API). No network: the
download is replaced by an in-memory archive laid out like GitHub's tarballs."""

import io
import json
import tarfile
import urllib.error
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.app import app
from cloudsmell_polyglot import github
from cloudsmell_polyglot.cli import main

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
BAD_PY = (EXAMPLES / "bad_app" / "handler.py").read_text()
BAD_TS = (EXAMPLES / "ts_bad_app" / "handler.ts").read_text()
GOOD_PY = (EXAMPLES / "good_app" / "handler.py").read_text()


def tarball(files: dict, top="acme-shop-1a2b3c4", symlinks=()) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        root = tarfile.TarInfo(top)
        root.type = tarfile.DIRTYPE
        tar.addfile(root)
        for path, content in files.items():
            data = content.encode() if isinstance(content, str) else content
            info = tarfile.TarInfo(f"{top}/{path}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        for path, target in symlinks:
            info = tarfile.TarInfo(f"{top}/{path}")
            info.type, info.linkname = tarfile.SYMTYPE, target
            tar.addfile(info)
    return buf.getvalue()


REPO_FILES = {
    "src/orders/handler.py": BAD_PY,
    "src/orders/clean.py": GOOD_PY,
    "web/handler.ts": BAD_TS,
    "node_modules/lib/handler.ts": BAD_TS,      # dependency folder: skipped
    ".venv/lib/x.py": BAD_PY,                   # virtualenv: skipped
    "README.md": "# shop",                       # unsupported type: ignored
    "src/big.py": "x = 1\n" * 200_000,           # over 1 MB: skipped and reported
    ".github/workflows/ci.yml": "on: [push]\njobs:\n  b:\n    runs-on: ubuntu-latest\n    steps:\n"
                                "      - uses: actions/checkout@v2\n",  # guardrail check only
}


@pytest.fixture
def fake_github(monkeypatch):
    """Serve tarball(REPO_FILES) for any repository; records the requested RepoRefs.
    The repository reports itself as a fork of upstream/shop."""
    requested = []
    monkeypatch.setattr(github, "repo_info", lambda repo, token=None: github.RepoInfo(
        full_name=f"{repo.owner}/{repo.repo}", default_branch="main", fork=True, private=False,
        parent="upstream/shop", parent_default_branch="develop"))

    @contextmanager
    def fake_open(repo, token):
        requested.append(repo)
        yield io.BytesIO(tarball(REPO_FILES, symlinks=[("src/link.py", "/etc/passwd")]))

    monkeypatch.setattr(github, "_open_archive", fake_open)
    return requested


# -- URL parsing -------------------------------------------------------------------

@pytest.mark.parametrize("url,expected", [
    ("https://github.com/acme/shop", ("acme", "shop", None, None)),
    ("github.com/acme/shop.git", ("acme", "shop", None, None)),
    ("https://github.com/acme/shop/", ("acme", "shop", None, None)),
    ("https://github.com/acme/shop/tree/release-2", ("acme", "shop", "release-2", None)),
    ("https://github.com/acme/shop/tree/main/services/orders", ("acme", "shop", "main", "services/orders")),
    ("https://www.github.com/acme/my.repo-name", ("acme", "my.repo-name", None, None)),
])
def test_parse_url(url, expected):
    r = github.parse_url(url)
    assert (r.owner, r.repo, r.ref, r.subpath) == expected


@pytest.mark.parametrize("text", ["./src", "https://gitlab.com/acme/shop", "https://github.com/acme", "github.com", "acme/shop"])
def test_not_github_urls(text):
    assert github.parse_url(text) is None


def test_explicit_ref_overrides_url():
    assert github.parse_url("https://github.com/acme/shop/tree/main", ref="feature/x").ref == "feature/x"


# -- archive reading ---------------------------------------------------------------

def test_reads_only_supported_source_files(fake_github):
    fetched = github.fetch(github.parse_url("https://github.com/acme/shop"), token="")
    assert sorted(p for p, _ in fetched.files) == ["src/orders/clean.py", "src/orders/handler.py", "web/handler.ts"]
    assert fetched.commit == "1a2b3c4"
    assert fetched.skipped == [{"path": "src/big.py", "reason": "file larger than 1000 KB"}]
    assert not fetched.truncated


def test_folder_in_url_limits_the_scan(fake_github):
    fetched = github.fetch(github.parse_url("https://github.com/acme/shop/tree/main/src/orders"), token="")
    assert sorted(p for p, _ in fetched.files) == ["src/orders/clean.py", "src/orders/handler.py"]


def test_file_limit_truncates(fake_github, monkeypatch):
    monkeypatch.setattr(github, "MAX_FILES", 1)
    fetched = github.fetch(github.parse_url("https://github.com/acme/shop"), token="")
    assert len(fetched.files) == 1 and fetched.truncated


def test_download_size_limit():
    data = tarball({"a.py": "x = 1\n" * 50_000})
    with pytest.raises(github.GitHubError, match="larger than"):
        github.read_archive(github._Limited(io.BytesIO(data), 100), github.RepoRef("a", "b"))


@pytest.mark.parametrize("code,message", [(404, "not found"), (403, "rate limit"), (500, "HTTP 500")])
def test_http_errors_become_readable_messages(monkeypatch, code, message):
    def fail(*a, **k):
        raise urllib.error.HTTPError("https://api.github.com", code, "x", {}, None)

    monkeypatch.setattr(github.urllib.request, "urlopen", fail)
    with pytest.raises(github.GitHubError, match=message):
        github.fetch(github.RepoRef("acme", "shop"), token="")


def test_public_download_uses_the_archive_link(monkeypatch):
    seen = {}

    def capture(req, **kw):
        seen["url"], seen["headers"] = req.full_url, dict(req.header_items())
        raise urllib.error.HTTPError(req.full_url, 404, "x", {}, None)

    monkeypatch.setattr(github.urllib.request, "urlopen", capture)
    with pytest.raises(github.GitHubError, match="if it is private, set GITHUB_TOKEN"):
        github.fetch(github.RepoRef("acme", "shop"), token="")
    assert seen["url"] == "https://github.com/acme/shop/archive/HEAD.tar.gz"
    assert "Authorization" not in seen["headers"]
    assert github.archive_url(github.RepoRef("acme", "shop", ref="feature/x"), None) == "https://github.com/acme/shop/archive/feature/x.tar.gz"


def test_token_download_uses_the_rest_api(monkeypatch):
    seen = {}

    def capture(req, **kw):
        seen["url"], seen["headers"] = req.full_url, dict(req.header_items())
        raise urllib.error.HTTPError(req.full_url, 404, "x", {}, None)

    monkeypatch.setattr(github.urllib.request, "urlopen", capture)
    with pytest.raises(github.GitHubError):
        github.fetch(github.RepoRef("acme", "shop", ref="v1.2"), token="t0k")
    assert seen["url"] == "https://api.github.com/repos/acme/shop/tarball/v1.2"
    assert seen["headers"]["Authorization"] == "Bearer t0k"


# -- CLI ---------------------------------------------------------------------------

def test_cli_scans_github_url(fake_github, capsys):
    assert main(["scan", "https://github.com/acme/shop", "--format", "json"]) == 1
    out = json.loads(capsys.readouterr().out)
    files = {f["file"] for f in out["findings"]}
    assert files == {"acme/shop/src/orders/handler.py", "acme/shop/web/handler.ts"}
    assert {f["rule_id"] for f in out["findings"]} == {"CS-001", "CS-003", "CS-004"}


def test_cli_mixes_local_paths_and_urls(fake_github, capsys):
    assert main(["scan", str(EXAMPLES / "good_app"), "https://github.com/acme/shop/tree/main/web", "--format", "text"]) == 1
    captured = capsys.readouterr()
    assert "acme/shop/web/handler.ts" in captured.out
    assert "acme/shop@main/web at 1a2b3c4: 1 file(s) scanned" in captured.err


def test_cli_reports_github_errors(monkeypatch, capsys):
    def fail(repo, token):
        raise github.GitHubError("repository or ref not found: acme/nope")

    monkeypatch.setattr(github, "_open_archive", fail)
    assert main(["scan", "https://github.com/acme/nope"]) == 2
    assert "not found" in capsys.readouterr().err


# -- web API -----------------------------------------------------------------------

client = TestClient(app)


def test_api_scan_github(fake_github):
    r = client.post("/api/scan/github", json={"url": "https://github.com/acme/shop"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["summary"]["files_scanned"] == 3 and body["summary"]["blocked"]
    assert body["repository"]["commit"] == "1a2b3c4" and body["repository"]["url"] == "https://github.com/acme/shop"
    # Source is returned only for files with findings (for the code view).
    assert sorted(f["path"] for f in body["files"]) == ["src/orders/handler.py", "web/handler.ts"]
    assert {"path": "src/big.py", "reason": "file larger than 1000 KB"} in body["skipped"]
    # The same download also checks the GitHub Actions workflows against the guardrails.
    g = body["guardrails"]
    assert g["summary"]["workflows"] == 1 and g["summary"]["errors"] >= 2
    assert {i["rule_id"] for i in g["workflows"][0]["issues"]} >= {"GHA-001", "GHA-002", "GHA-015"}
    assert {i["rule_id"] for i in g["repository"]} == {"GHA-017", "GHA-018"}
    assert ".github/workflows/ci.yml" in g["files"]
    assert not any(x["path"].startswith(".github/") for x in body["skipped"])  # not reported as unsupported


def test_api_scan_github_folder_still_checks_root_workflows(fake_github):
    body = client.post("/api/scan/github", json={"url": "https://github.com/acme/shop/tree/main/web"}).json()
    assert body["summary"]["files_scanned"] == 1  # only web/
    assert body["guardrails"]["summary"]["workflows"] == 1


def test_api_rejects_non_github_urls():
    assert client.post("/api/scan/github", json={"url": "https://example.com/x/y"}).status_code == 422


def test_api_reports_fetch_errors(monkeypatch):
    def fail(repo, token):
        raise github.GitHubError("repository or ref not found: acme/nope")

    monkeypatch.setattr(github, "_open_archive", fail)
    r = client.post("/api/scan/github", json={"url": "https://github.com/acme/nope"})
    assert r.status_code == 400 and "not found" in r.json()["detail"]


# -- fork status (needed to raise a pull request later) ---------------------------

def test_api_reports_fork_status(fake_github):
    repo = client.post("/api/scan/github", json={"url": "https://github.com/acme/shop"}).json()["repository"]
    assert (repo["fork"], repo["parent"], repo["default_branch"]) == (True, "upstream/shop", "main")


def test_fork_status_unknown_does_not_break_the_scan(fake_github, monkeypatch):
    monkeypatch.setattr(github, "repo_info", lambda repo, token=None: None)
    body = client.post("/api/scan/github", json={"url": "https://github.com/acme/shop"}).json()
    assert body["summary"]["files_scanned"] == 3
    assert body["repository"]["fork"] is None


def test_repo_info_parses_the_api_response(monkeypatch):
    payload = {"full_name": "me/shop", "default_branch": "main", "fork": True, "private": False,
               "parent": {"full_name": "acme/shop", "default_branch": "develop"}}

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(github.urllib.request, "urlopen", lambda req, **kw: Resp(json.dumps(payload).encode()))
    info = github.repo_info(github.RepoRef("me", "shop"), token="")
    assert (info.fork, info.parent, info.parent_default_branch) == (True, "acme/shop", "develop")


def test_repo_info_returns_none_when_github_is_unavailable(monkeypatch):
    def fail(*a, **k):
        raise urllib.error.HTTPError("x", 403, "rate limited", {}, None)

    monkeypatch.setattr(github.urllib.request, "urlopen", fail)
    assert github.repo_info(github.RepoRef("me", "shop"), token="") is None


def test_keeps_root_waiver_file_and_config():
    from pathlib import PurePosixPath
    from cloudsmell_polyglot.github import RepoRef, _keep
    repo = RepoRef("o", "r")
    assert _keep(PurePosixPath("cloudcostguard-waivers.yml"), repo)
    assert _keep(PurePosixPath(".cloudcostguard.yml"), repo)
    assert not _keep(PurePosixPath("sub/cloudcostguard-waivers.yml"), repo)
    assert not _keep(PurePosixPath("README.md"), repo)
