"""Phase 2: "Fix All Errors & Warnings" engine (oracle/autofix.py), with a scripted LLM."""

from pathlib import Path

import pytest

from oracle import autofix
from oracle.autofix import READY_MESSAGE, NOTHING_FIXED_MESSAGE, extract_block, fix_all
from oracle.llm import LLMError

EX = Path(__file__).resolve().parents[1] / "examples"
BAD_PY, GOOD_PY = (EX / "bad_app/handler.py").read_text(), (EX / "good_app/handler.py").read_text()
BAD_TS, GOOD_TS = (EX / "ts_bad_app/handler.ts").read_text(), (EX / "ts_good_app/handler.ts").read_text()

# bad_app/handler.py with only the CS-004 client moved to module level.
PARTIAL_PY = BAD_PY.replace(
    'BUCKET = os.environ.get("ARCHIVE_BUCKET", "order-archive")\n',
    'BUCKET = os.environ.get("ARCHIVE_BUCKET", "order-archive")\ns3 = boto3.client("s3")\n',
).replace('    s3 = boto3.client("s3")  # smell: CS-004\n', "")


def py(code):
    return f"Here is the fix:\n```python\n{code}```\n"


def ts(code):
    return f"```typescript\n{code}```"


class ScriptedLLM:
    """Returns the scripted answers in order (per call); records the prompts."""

    def __init__(self, *answers):
        self.answers, self.prompts = list(answers), []

    def __call__(self, system, prompt):
        self.prompts.append(prompt)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def statuses(state, path):
    return sorted((i.rule_id, i.status) for i in state.issues if i.file == path)


def test_fixes_python_and_typescript_files():
    files = {"app/handler.py": BAD_PY, "web/handler.ts": BAD_TS, "app/clean.py": GOOD_PY}
    original = dict(files)
    state = fix_all(files, ScriptedLLM(py(GOOD_PY), ts(GOOD_TS)))
    assert files == original  # inputs are never modified
    assert [f.path for f in state.files] == ["app/handler.py", "web/handler.ts"]  # clean file not touched
    assert all(f.status == "fixed" and f.fixed for f in state.files)
    assert all(i.status == "fixed" for i in state.issues)
    assert state.done and state.message == READY_MESSAGE
    summary = state.to_dict()["summary"]
    assert summary == {"total": 6, "fixed": 6, "not_fixed": 0, "pending": 0, "files_changed": 2}
    assert state.files[0].diff.startswith("--- a/app/handler.py\n+++ b/app/handler.py")


def test_prompt_has_file_findings_and_fix_hints():
    llm = ScriptedLLM(py(GOOD_PY))
    fix_all({"handler.py": BAD_PY}, llm)
    prompt = llm.prompts[0]
    assert "CS-001 N+1 cloud calls" in prompt and "Fix hint:" in prompt
    assert "line 15: CS-001 [error] S3 put_object called inside for-loop" in prompt
    assert BAD_PY in prompt


def test_partial_fix_keeps_best_attempt_and_reports_the_rest():
    llm = ScriptedLLM(py(PARTIAL_PY), py(PARTIAL_PY), py(PARTIAL_PY))
    state = fix_all({"handler.py": BAD_PY}, llm, max_attempts=3)
    f = state.files[0]
    # Attempt 2 returns the partly fixed file unchanged, so the file stops there
    # instead of paying for attempt 3 (token saving).
    assert f.status == "partial" and f.fixed == PARTIAL_PY and f.attempts == 2
    assert len(llm.prompts) == 2
    assert statuses(state, "handler.py") == [("CS-001", "not_fixed"), ("CS-003", "not_fixed"), ("CS-004", "fixed")]
    assert all(i.reason == "still present after 2 attempt(s)" for i in state.issues if i.status == "not_fixed")
    assert "these smells are still present" in llm.prompts[1]
    assert PARTIAL_PY in llm.prompts[1]  # the retry builds on the best version so far
    assert state.message == READY_MESSAGE  # something was fixed


def test_retry_that_fixes_nothing_more_stops_early():
    # Attempt 2 is a different file but still has the same 2 smells: no progress, stop.
    other = PARTIAL_PY.replace("def lambda_handler", "# reworded\ndef lambda_handler")
    llm = ScriptedLLM(py(PARTIAL_PY), py(other), py(GOOD_PY))
    state = fix_all({"handler.py": BAD_PY}, llm, max_attempts=3)
    assert state.files[0].attempts == 2 and len(llm.prompts) == 2
    assert state.files[0].fixed == PARTIAL_PY  # the best version is kept


def test_attempt_that_introduces_a_new_smell_is_rejected():
    new_smell = GOOD_PY.replace("    orders = event[\"orders\"]\n",
                                "    orders = event[\"orders\"]\n    for o in orders:\n        s3.head_object(Bucket=BUCKET, Key=o['id'])\n")
    llm = ScriptedLLM(py(new_smell), py(GOOD_PY))
    state = fix_all({"handler.py": BAD_PY}, llm)
    assert state.files[0].status == "fixed" and state.files[0].attempts == 2
    assert "introduced new smells" in llm.prompts[1] and "head_object" in llm.prompts[1]


def test_unparseable_attempt_is_retried():
    llm = ScriptedLLM(py("def lambda_handler(event, context:\n"), py(GOOD_PY))
    state = fix_all({"handler.py": BAD_PY}, llm)
    assert state.files[0].status == "fixed"
    assert "does not parse" in llm.prompts[1]


def test_typescript_syntax_errors_are_rejected():
    broken = GOOD_TS.replace("const s3 = new S3Client({});", "const s3 = new S3Client({;")
    llm = ScriptedLLM(ts(broken), ts(GOOD_TS))
    state = fix_all({"handler.ts": BAD_TS}, llm)
    assert state.files[0].status == "fixed"
    # The retry is told where the error is, so the model can correct it.
    line = broken.splitlines().index(next(l for l in broken.splitlines() if "new S3Client({;" in l)) + 1
    assert "TypeScript syntax errors (line" in llm.prompts[1]
    assert f"line {line}:" in llm.prompts[1] and "new S3Client({;" in llm.prompts[1]


def test_nothing_fixed_is_reported_not_hidden():
    state = fix_all({"handler.py": BAD_PY}, ScriptedLLM(py(BAD_PY), py(BAD_PY)), max_attempts=2)
    f = state.files[0]
    assert f.status == "failed" and f.fixed is None and f.message == "the file came back unchanged"
    assert all(i.status == "not_fixed" and i.reason == "the file came back unchanged" for i in state.issues)
    assert state.message == NOTHING_FIXED_MESSAGE


def test_llm_error_stops_and_marks_remaining_files():
    files = {"a/handler.py": BAD_PY, "b/handler.ts": BAD_TS}
    state = fix_all(files, ScriptedLLM(LLMError("HTTP 402: insufficient credits")))
    assert [f.status for f in state.files] == ["failed", "failed"]
    assert all(i.status == "not_fixed" and "LLM unavailable" in i.reason and "402" in i.reason for i in state.issues)
    assert state.files[1].message.startswith("not attempted:")


def test_large_files_are_skipped_with_a_reason(monkeypatch):
    monkeypatch.setattr(autofix, "MAX_FILE_BYTES", 100)
    state = fix_all({"handler.py": BAD_PY}, ScriptedLLM())
    assert state.files[0].status == "skipped"
    assert all(i.status == "not_fixed" and "fix it by hand" in i.reason for i in state.issues)


def test_progress_updates_show_each_stage():
    seen = []
    fix_all({"handler.py": BAD_PY}, ScriptedLLM(py(GOOD_PY)),
            on_update=lambda state, msg: seen.append((msg, [i.status for i in state.issues])))
    messages = [m for m, _ in seen if m]
    assert messages[0] == "3 issue(s) in 1 file(s) to fix"
    assert "Fixing handler.py (3 issue(s))" in messages
    assert messages[-1] == "Done: 3 of 3 issue(s) fixed"
    assert any(set(s) == {"fixing"} for _, s in seen)  # issues shown as in progress


def test_extract_block_takes_the_last_fenced_block():
    assert extract_block("a\n```ts\nx = 1\n```\nthen\n```typescript\ny = 2\n```") == "y = 2\n"
    assert extract_block("no fences") == "no fences\n"


# -- web API: POST /api/fix, live job, download --------------------------------------

import io as _io
import time as _time
import zipfile as _zipfile

from fastapi.testclient import TestClient

import api.bench_routes as _br
import api.fix_routes as _fr
from api.app import app

client = TestClient(app)


def _wait(job_id, timeout=10):
    deadline = _time.monotonic() + timeout
    while _time.monotonic() < deadline:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("done", "failed"):
            return job
        _time.sleep(0.05)
    raise AssertionError("job did not finish")


@pytest.fixture
def scripted(monkeypatch):
    def install(*answers):
        llm = ScriptedLLM(*answers)
        monkeypatch.setattr(_fr, "_make_llm", lambda model: llm)
        return llm
    return install


def test_api_fix_all_runs_as_a_job(scripted):
    scripted(py(GOOD_PY), ts(GOOD_TS))
    repo = {"owner": "me", "repo": "shop", "commit": "abc1234"}
    r = client.post("/api/fix", json={"files": [{"path": "app/handler.py", "content": BAD_PY},
                                                {"path": "web/handler.ts", "content": BAD_TS},
                                                {"path": "README.md", "content": "# x"}],
                                      "label": "me/shop", "repository": repo})
    assert r.status_code == 202, r.text
    job = _wait(r.json()["id"])
    assert job["status"] == "done" and job["kind"] == "autofix"
    result = job["result"]
    assert result["summary"]["fixed"] == 6 and result["message"] == READY_MESSAGE
    assert result["repository"] == repo and result["label"] == "me/shop"
    assert any("all issues fixed" in line["message"] for line in job["log"])

    z = client.get(f"/api/fix/{job['id']}/download")
    assert z.status_code == 200 and z.headers["content-type"] == "application/zip"
    names = _zipfile.ZipFile(_io.BytesIO(z.content)).namelist()
    assert sorted(names) == ["app/handler.py", "web/handler.ts"]


def test_api_fix_requires_supported_files(scripted):
    scripted()
    r = client.post("/api/fix", json={"files": [{"path": "notes.md", "content": "x"}]})
    assert r.status_code == 422


def test_api_fix_without_llm_key_is_a_clear_error(monkeypatch):
    from fastapi import HTTPException

    def no_key(model):
        raise HTTPException(409, "environment variable OPENROUTER_API_KEY is not set")

    monkeypatch.setattr(_fr, "_make_llm", no_key)
    r = client.post("/api/fix", json={"files": [{"path": "h.py", "content": BAD_PY}]})
    assert r.status_code == 409 and "OPENROUTER_API_KEY" in r.json()["detail"]


def test_api_download_needs_a_finished_job_with_changes(scripted):
    scripted(py(BAD_PY), py(BAD_PY), py(BAD_PY))
    job = _wait(client.post("/api/fix", json={"files": [{"path": "h.py", "content": BAD_PY}]}).json()["id"])
    assert job["result"]["message"] == NOTHING_FIXED_MESSAGE
    assert client.get(f"/api/fix/{job['id']}/download").status_code == 404
    assert client.get("/api/fix/nope/download").status_code == 404


def test_fix_result_survives_a_server_restart(scripted, monkeypatch, tmp_path):
    from api import bench_routes, jobs as jobs_mod
    monkeypatch.setattr(bench_routes, "DATA_DIR", tmp_path)
    scripted(py(GOOD_PY))
    job = _wait(client.post("/api/fix", json={"files": [{"path": "h.py", "content": BAD_PY}],
                                              "repository": {"owner": "me", "repo": "shop", "commit": "abc1234"}}).json()["id"])
    assert (tmp_path / "fix-results" / f"{job['id']}.json").is_file()
    monkeypatch.setattr(jobs_mod.jobs, "_jobs", {})  # what a restart does to in-memory jobs
    again = client.get(f"/api/jobs/{job['id']}").json()
    assert again["status"] == "done" and again["result"]["summary"]["fixed"] == 3
    assert client.get(f"/api/fix/{job['id']}/download").status_code == 200


def test_same_call_moved_to_another_loop_kind_is_not_a_new_smell():
    from oracle.autofix import _key, _new_smells
    from cloudsmell_polyglot.models import Finding
    before = Finding("A.java", 10, "CS-001", "S3 putObject called inside for-each loop", "error")
    after = Finding("A.java", 30, "CS-001", "S3 putObject called inside .map() callback", "error")
    assert _key(before) == _key(after)
    assert _new_smells([before], [after]) == []


# ---------- token saving: SEARCH/REPLACE edits (client request, Dec 2026) ----------

from oracle.autofix import apply_edits, parse_edits  # noqa: E402
from oracle.llm import sum_usage, usage_of  # noqa: E402


def edit(search, replace):
    return f"<<<<<<< SEARCH\n{search}=======\n{replace}>>>>>>> REPLACE\n"


def edits_for(before, after):
    """SEARCH/REPLACE edits turning `before` into `after`, one per changed region (like a model would)."""
    import difflib
    a, b = before.splitlines(keepends=True), after.splitlines(keepends=True)
    out = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b).get_opcodes():
        if tag == "equal":
            continue
        lo, hi = max(i1 - 1, 0), min(i2 + 1, len(a))  # one line of context for uniqueness
        out.append(edit("".join(a[lo:hi]), "".join(a[lo:i1] + b[j1:j2] + a[i2:hi])))
    return "".join(out)


def test_parse_and_apply_edits():
    src = "a = 1\nb = 2\nc = 3\n"
    answer = "Sure.\n" + edit("b = 2\n", "b = 20\n") + edit("c = 3\n", "")
    assert parse_edits(answer) == [("b = 2\n", "b = 20\n"), ("c = 3\n", "")]
    assert apply_edits(src, parse_edits(answer)) == "a = 1\nb = 20\n"


def test_apply_edits_tolerates_trailing_whitespace_but_not_ambiguity():
    assert apply_edits("x = 1   \ny = 2\n", [("x = 1\n", "x = 9\n")]) == "x = 9\ny = 2\n"
    with pytest.raises(ValueError, match="not found"):
        apply_edits("x = 1\n", [("z = 1\n", "")])
    with pytest.raises(ValueError, match="matches 2 places"):
        apply_edits("x = 1\nx = 1\n", [("x = 1\n", "x = 2\n")])


def test_fix_with_edits_only_sends_changed_lines():
    llm = ScriptedLLM(edits_for(BAD_PY, GOOD_PY))
    state = fix_all({"handler.py": BAD_PY}, llm)
    assert state.files[0].status == "fixed" and state.files[0].fixed == GOOD_PY
    assert all(i.status == "fixed" for i in state.issues)


def test_unappliable_edits_fall_back_to_whole_file():
    llm = ScriptedLLM(edit("this line is not in the file\n", "x\n"), py(GOOD_PY))
    state = fix_all({"handler.py": BAD_PY}, llm, max_attempts=3)
    assert state.files[0].status == "fixed" and state.files[0].attempts == 2
    assert "the edits could not be applied" in llm.prompts[1]
    assert "Return the complete fixed file" in llm.prompts[1]
    assert "Return the complete fixed file" not in llm.prompts[0]


def test_prompt_only_has_guidance_for_rules_in_the_file():
    llm = ScriptedLLM(py(GOOD_TS))
    only_cs004 = 'import { S3Client } from "@aws-sdk/client-s3";\nexport const handler = async () => {\n  const s3 = new S3Client({});\n  return s3;\n};\n'
    fix_all({"h.ts": only_cs004}, llm, max_attempts=1)
    assert "CS-004" in llm.prompts[0]
    assert "BatchGetItem" not in llm.prompts[0]  # CS-001 guidance is not sent for a file without CS-001


def test_usage_helpers():
    class Fake:
        usage = [{"input_tokens": 10, "output_tokens": 5}, {"input_tokens": 1, "output_tokens": 2, "reasoning_tokens": 1}]
    assert sum_usage(usage_of(Fake())) == {"input_tokens": 11, "output_tokens": 7, "reasoning_tokens": 1,
                                           "total_tokens": 18, "calls": 2}
    assert usage_of(lambda s, p: "") == []


# ---------- waivers (chatbot "exclude", Dec 2026) ----------

# The good version, but with the per-invocation client (CS-004) left where it was.
GOOD_KEEP_CS004 = GOOD_PY.replace('s3 = boto3.client("s3")  # created once, reused across warm invocations\n', "").replace(
    '    orders = event["orders"]\n', '    s3 = boto3.client("s3")\n    orders = event["orders"]\n', 1)

WAIVE_CS004 = "waivers:\n  - file: app/handler.py\n    rule: CS-004\n    reason: created once per cold start anyway\n"


def test_waived_findings_are_not_fixed():
    from cloudsmell_polyglot.config import parse_waivers
    state = fix_all({"app/handler.py": BAD_PY}, ScriptedLLM(py(GOOD_KEEP_CS004)), waivers=parse_waivers(WAIVE_CS004))
    assert sorted(i.rule_id for i in state.issues) == ["CS-001", "CS-003"]  # CS-004 is not an issue to fix
    assert all(i.status == "fixed" for i in state.issues) and state.files[0].status == "fixed"


def test_a_fix_that_changes_excluded_code_is_rejected():
    from cloudsmell_polyglot.config import parse_waivers
    llm = ScriptedLLM(py(GOOD_PY), py(GOOD_KEEP_CS004))  # 1st answer also moves the excluded client
    state = fix_all({"app/handler.py": BAD_PY}, llm, waivers=parse_waivers(WAIVE_CS004))
    assert 'boto3.client("s3")\n    orders' in state.files[0].fixed  # the excluded line is kept
    assert "excluded" in llm.prompts[0] and "CS-004" in llm.prompts[0]   # the model was told to leave it
    assert "changed code the user excluded" in llm.prompts[1]



def test_api_fix_commits_edited_waivers_with_a_minimal_config(scripted):
    scripted(py(GOOD_KEEP_CS004))
    files = [{"path": "app/handler.py", "content": BAD_PY}, {"path": "cloudcostguard-waivers.yml", "content": WAIVE_CS004}]
    job = _wait(client.post("/api/fix", json={"files": files, "waivers_edited": True}).json()["id"])
    result = job["result"]
    assert sorted(i["rule_id"] for i in result["issues"]) == ["CS-001", "CS-003"]
    assert result["extra_files"]["cloudcostguard-waivers.yml"] == WAIVE_CS004
    assert "cloudcostguard-waivers.yml" in result["extra_files"][".cloudcostguard.yml"]
    names = _zipfile.ZipFile(_io.BytesIO(client.get(f"/api/fix/{job['id']}/download").content)).namelist()
    assert sorted(names) == [".cloudcostguard.yml", "app/handler.py", "cloudcostguard-waivers.yml"]


def test_api_fix_unchanged_waivers_are_not_committed(scripted):
    scripted(py(GOOD_PY))
    files = [{"path": "app/handler.py", "content": BAD_PY}, {"path": "cloudcostguard-waivers.yml", "content": WAIVE_CS004},
             {"path": ".cloudcostguard.yml", "content": "waivers:\n  - cloudcostguard-waivers.yml\n"}]
    job = _wait(client.post("/api/fix", json={"files": files}).json()["id"])
    assert job["result"]["extra_files"] == {}


def test_api_fix_skips_findings_removed_on_the_website(scripted):
    from cloudsmell_polyglot.engine import scan_texts
    scripted(py(GOOD_KEEP_CS004))
    cs004 = next(f for f in scan_texts([("app/handler.py", BAD_PY)]) if f.rule_id == "CS-004")
    skip = [{"file": "app/handler.py", "line": cs004.line, "rule_id": "CS-004"}]
    job = _wait(client.post("/api/fix", json={"files": [{"path": "app/handler.py", "content": BAD_PY}], "skip": skip}).json()["id"])
    result = job["result"]
    assert "CS-004" not in [i["rule_id"] for i in result["issues"]]
    assert result["skipped"] == skip and result["extra_files"] == {}  # only for this fix: no waiver file
    assert all(i["status"] == "fixed" for i in result["issues"])
    assert 'boto3.client("s3")\n    orders' in result["files"][0]["fixed"]  # the removed one is still there


def test_pr_plan_lists_waiver_files():
    from oracle.pull_request import commit_message, pr_body
    msg = commit_message([], ["cloudcostguard-waivers.yml"])
    assert "documented exceptions" in msg
    assert "accepted as exceptions" in pr_body([], [], ["a.py", "cloudcostguard-waivers.yml"])
