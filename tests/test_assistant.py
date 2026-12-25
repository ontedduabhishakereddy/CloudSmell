"""Website AI assistant (client request, Dec 2026): review, accuracy %, exclude / include lines."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.app import app
from cloudsmell_polyglot.config import parse_waivers
from oracle import assistant
from oracle.assistant import Review, answer, finding_key
from oracle.llm import LLMError

EX = Path(__file__).resolve().parents[1] / "examples"
# Sample with 5 findings: handler.ts:7 CS-004, :10 CS-001, :13 CS-003; ordersRepo.ts:10 CS-001, :16 CS-003.
DEMO = (EX / "ts_bad_app" / "handler.ts").read_text()
FILES = [{"path": "ts_bad_app/handler.ts", "content": DEMO},
         {"path": "ts_bad_app/ordersRepo.ts", "content": (EX / "ts_bad_app" / "ordersRepo.ts").read_text()}]
client = TestClient(app)


class FakeChat:
    """Scripted model: each step returns the next (text, [(tool name, args), ...])."""

    def __init__(self, *steps):
        self.steps, self.results, self.usage = list(steps), [], []

    def step(self):
        text, calls = self.steps.pop(0)
        self.usage.append({"input_tokens": 100, "output_tokens": 10})
        return {"text": text, "tool_calls": [{"id": f"c{n}", "name": n_, "args": a} for n, (n_, a) in enumerate(calls)]}

    def add_tool_results(self, results):
        self.results.append(results)


def scanned_review(ratings=None, files=FILES):
    r = client.post("/api/scan", json={"files": files}).json()
    return Review(files={f["path"]: f["content"] for f in files}, findings=r["findings"], waived=r["waived"],
                  waivers=r["waivers"], ratings=ratings or {})


def test_context_lists_findings_with_ids_and_accuracy():
    review = scanned_review()
    ctx = review.context()
    assert "F1 | ts_bad_app/handler.ts:7 | CS-004 error" in ctx
    assert "Your review: no findings rated yet (5 unrated)" in ctx
    assert DEMO not in ctx  # code is only sent on request (show_code), to save tokens


def test_show_code_and_explain_rule():
    review = scanned_review()
    chat = FakeChat(("", [("show_code", {"finding_id": "f1"}), ("explain_rule", {"rule_id": "CS-004"})]), ("It is real.", []))
    reply = answer(None, review, [{"role": "user", "content": "is F1 real?"}], session=chat)
    code, rule = chat.results[0][0][1], chat.results[0][1][1]
    marked = [line for line in code.splitlines() if line.startswith(">")]
    assert len(marked) == 1 and marked[0].split("|")[0].strip("> ") == "7" and "new S3Client({})" in marked[0]
    assert "lines 1-13" in code
    assert "Client per call" in rule
    assert reply.text == "It is real." and reply.actions == []
    assert reply.usage["calls"] == 2 and reply.usage["input_tokens"] == 200


def test_rating_updates_accuracy():
    review = scanned_review()
    chat = FakeChat(("", [("rate_findings", {"finding_ids": ["F1", "F2"], "verdict": "correct"}),
                          ("rate_findings", {"finding_ids": ["F3"], "verdict": "false_positive"})]), ("Saved.", []))
    reply = answer(None, review, [{"role": "user", "content": "F1 F2 right, F3 wrong"}], session=chat)
    assert [a["verdict"] for a in reply.actions] == ["correct", "false_positive"]
    assert reply.actions[0]["findings"][0]["key"] == "ts_bad_app/handler.ts:7:CS-004"
    assert review.accuracy() == {"rated": 3, "correct": 2, "false_positive": 1, "unrated": 2, "percent": 67}
    assert "Your review: 67%" in chat.results[0][1][1]


def test_exclude_is_only_a_proposal():
    review = scanned_review()
    chat = FakeChat(("", [("propose_exclude", {"finding_ids": ["F3"], "reason": "  small   bucket "})]),
                    ("Press Confirm to exclude it.", []))
    reply = answer(None, review, [{"role": "user", "content": "ignore the pagination one"}], session=chat)
    (action,) = reply.actions
    assert action["type"] == "exclude"
    assert action["waivers"] == [{"file": "ts_bad_app/handler.ts", "rule": "CS-003", "line": 13, "reason": "small bucket"}]
    assert "must press Confirm" in chat.results[0][0][1]


def test_bad_ids_are_rejected_without_actions():
    review = scanned_review()
    chat = FakeChat(("", [("propose_exclude", {"finding_ids": ["F99"], "reason": "x"}),
                          ("rate_findings", {"finding_ids": ["F1"], "verdict": "maybe"}),
                          ("propose_include", {"waiver_ids": ["K1"]})]), ("ok", []))
    reply = answer(None, review, [{"role": "user", "content": "x"}], session=chat)
    assert reply.actions == []
    assert all(r[1].startswith("Nothing") for r in chat.results[0])


def test_include_proposes_removing_a_waiver():
    waivers = "waivers:\n  - file: ts_bad_app/handler.ts\n    rule: CS-003\n    reason: small bucket\n"
    files = FILES + [{"path": "cloudcostguard-waivers.yml", "content": waivers}]
    review = scanned_review(files=files)
    assert "W1 | ts_bad_app/handler.ts:13 | CS-003 | small bucket" in review.context()
    chat = FakeChat(("", [("propose_include", {"waiver_ids": ["k1"]})]), ("Confirm to include it again.", []))
    reply = answer(None, review, [{"role": "user", "content": "bring it back"}], session=chat)
    assert reply.actions == [{"type": "include", "waivers": [
        {"file": "ts_bad_app/handler.ts", "rule": "CS-003", "line": None, "reason": "small bucket"}]}]


def test_tool_rounds_are_capped():
    review = scanned_review()
    steps = [("", [("show_code", {"finding_id": "F1"})])] * (assistant.MAX_TOOL_ROUNDS + 2)
    chat = FakeChat(*steps)
    reply = answer(None, review, [{"role": "user", "content": "loop"}], session=chat)
    assert len(chat.usage) == assistant.MAX_TOOL_ROUNDS and reply.text


# ---------- API ----------

@pytest.fixture
def scripted_chat(monkeypatch):
    def install(*steps):
        fake = FakeChat(*steps)
        monkeypatch.setattr(assistant, "make_chat", lambda cfg, system, history, tools: fake)
        return fake
    return install


def test_api_chat_rescans_and_returns_actions(scripted_chat):
    scripted_chat(("", [("rate_findings", {"finding_ids": ["F2"], "verdict": "correct"})]), ("Marked.", []))
    key = finding_key({"file": "ts_bad_app/handler.ts", "line": 7, "rule_id": "CS-004"})
    r = client.post("/api/chat", json={"messages": [{"role": "user", "content": "F2 is right"}], "files": FILES,
                                       "ratings": {key: "false_positive"}})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["reply"] == "Marked." and body["actions"][0]["type"] == "rate"
    assert body["accuracy"]["rated"] == 2 and body["accuracy"]["percent"] == 50


def test_api_chat_needs_a_user_message_last(scripted_chat):
    scripted_chat()
    r = client.post("/api/chat", json={"messages": [{"role": "assistant", "content": "hi"}], "files": FILES})
    assert r.status_code == 422


def test_api_chat_reports_llm_errors(monkeypatch):
    def broken(cfg, system, history, tools):
        raise LLMError("environment variable GEMINI_KEY is not set")
    monkeypatch.setattr(assistant, "make_chat", broken)
    r = client.post("/api/chat", json={"messages": [{"role": "user", "content": "hi"}], "files": FILES})
    assert r.status_code == 409 and "not set" in r.json()["detail"]


def test_api_apply_waivers_add_then_remove():
    entry = {"file": "ts_bad_app/handler.ts", "rule": "CS-003", "line": 13, "reason": "small bucket"}
    r = client.post("/api/waivers/apply", json={"files": FILES, "add": [entry, entry]}).json()
    assert r["path"] == "cloudcostguard-waivers.yml" and r["count"] == 1  # duplicates are not added twice
    assert [(w.file, w.rule, w.line, w.reason) for w in parse_waivers(r["content"])] == [
        ("ts_bad_app/handler.ts", "CS-003", 13, "small bucket")]
    # The rescan with the new file waives the finding.
    scan = client.post("/api/scan", json={"files": FILES + [{"path": r["path"], "content": r["content"]}]}).json()
    assert scan["summary"]["waived"] == 1 and scan["summary"]["total"] == 4

    r2 = client.post("/api/waivers/apply", json={"files": [{"path": r["path"], "content": r["content"]}],
                                                 "remove": [entry]}).json()
    assert r2["count"] == 0 and parse_waivers(r2["content"]) == []


def test_api_apply_waivers_needs_a_reason():
    r = client.post("/api/waivers/apply", json={"add": [{"file": "a.py", "rule": "CS-001", "reason": " "}]})
    assert r.status_code == 422


# ---------------------------------------------------------------- agent tools (client spec "AI Agent", Dec 9)

import json  # noqa: E402

from oracle.assistant import AgentHooks  # noqa: E402


def run_tools(review, *calls, text="ok"):
    chat = FakeChat(("", list(calls)), (text, []))
    reply = answer(None, review, [{"role": "user", "content": "q"}], session=chat)
    return reply, [r[1] for r in chat.results[0]]


def test_explain_finding_follows_the_flow_and_parts():
    review = scanned_review()
    _, (full, why) = run_tools(review, ("explain_finding", {"finding_id": "F2"}),
                               ("explain_finding", {"finding_id": "F2", "part": "why"}))
    card = json.loads(full)
    assert card["rule_id"] == "CS-001" and card["line"] == 10
    for part in ("finding", "rationale", "remediation", "production_impact", "reliability"):
        assert part in card
    assert "staging" in card["production_impact"]["disclaimer"].lower()
    only_why = json.loads(why)
    assert "rationale" in only_why and "remediation" not in only_why


def test_explain_finding_redacts_secrets_in_code():
    key = "AKIA" + "ABCDEFGHIJKLMNOP"
    src = f'import boto3\nKEY = "{key}"\ndef f(ids):\n    for i in ids:\n        boto3.client("s3").get_object(Bucket="b", Key=i)\n'
    files = [{"path": "app.py", "content": src}]
    review = scanned_review(files=files)
    _, (out,) = run_tools(review, ("explain_finding", {"finding_id": "F1"}))
    assert key not in out


def test_reliability_and_scope_tools():
    review = scanned_review()
    _, (rel, overall, sc) = run_tools(review, ("reliability", {"finding_id": "F2"}), ("reliability", {}),
                                      ("scope", {}))
    rel = json.loads(rel)
    assert "detection_precision" in rel and "fix_quality" in rel
    assert "separate" in rel["note"]
    assert json.loads(overall)
    sc = json.loads(sc)
    assert {"scope", "llm_data", "approval", "flow"} <= set(sc)


def test_propose_fix_is_only_a_proposal():
    review = scanned_review()
    reply, (out,) = run_tools(review, ("propose_fix", {"reason": "fix all"}))
    (action,) = reply.actions
    assert action["type"] == "fix" and action["findings"] == 5 and action["by_rule"]["CS-001"] == 2
    assert "Confirm" in out


def test_propose_fix_with_nothing_to_fix():
    review = Review(files={}, findings=[], waived=[], waivers=[])
    reply, (out,) = run_tools(review, ("propose_fix", {}))
    assert reply.actions == [] and "Nothing to fix" in out
    assert "No scan is loaded" in review.context()


def test_scan_repository_loads_the_new_scan():
    scan = client.post("/api/scan", json={"files": FILES}).json()
    scan["files"] = FILES
    scan["repository"] = {"owner": "o", "repo": "r"}
    review = Review(files={}, findings=[], waived=[], waivers=[], ratings={"x": "correct"},
                    hooks=AgentHooks(scan_repository=lambda url: scan))
    reply, (out, card) = run_tools(review, ("scan_repository", {"url": "https://github.com/o/r"}),
                                   ("explain_finding", {"finding_id": "F1"}))
    assert reply.actions[0]["type"] == "scan_loaded" and reply.actions[0]["result"] is scan
    assert "o/r" in out and "5 finding(s)" in out
    assert json.loads(card)["file"] == "ts_bad_app/handler.ts"  # follow-ups use the new scan
    assert review.ratings == {}


def test_scan_repository_reports_failures():
    def boom(url):
        raise ValueError("not a GitHub repository URL")
    review = Review(files={}, findings=[], waived=[], waivers=[], hooks=AgentHooks(scan_repository=boom))
    reply, (out,) = run_tools(review, ("scan_repository", {"url": "x"}))
    assert reply.actions == [] and "not a GitHub repository URL" in out


def test_fix_status_reports_diff_and_verification():
    review = scanned_review()
    f = review.ids["F2"]
    report = {"summary": {"passed": 1, "failed": 0, "not_verified": 0}, "model": "m", "prompt_version": "p",
              "items": [{"file": f["file"], "line": f["line"], "rule_id": f["rule_id"], "status": "fixed",
                         "explanation": {"ai": ["batched"], "expected_change": "use BatchGetItem"},
                         "not_fixed_reason": None, "verification": {"status": "passed"}, "diff": "@@ -1 +1 @@\n-a\n+b"},
                        {"file": "other.ts", "line": 1, "rule_id": "CS-003", "status": "not_fixed",
                         "explanation": None, "not_fixed_reason": "x", "verification": None, "diff": ""}]}
    review.hooks = AgentHooks(fix_report=lambda: report, fix_job_id="abc123")
    _, (one, all_) = run_tools(review, ("fix_status", {"finding_id": "F2"}), ("fix_status", {"include_diff": False}))
    one = json.loads(one)
    assert len(one["items"]) == 1 and one["items"][0]["diff"].startswith("@@")
    assert one["items"][0]["verification"]["status"] == "passed"
    assert all("diff" not in i for i in json.loads(all_)["items"])
    assert "fix has been generated" in review.context()


def test_fix_status_without_a_fix():
    _, (out,) = run_tools(scanned_review(), ("fix_status", {}))
    assert "No fix" in out


def test_user_messages_are_redacted_before_the_llm(monkeypatch):
    seen = {}

    def fake_make_chat(cfg, system, history, tools):
        seen["history"] = history
        return FakeChat(("ok", []))
    monkeypatch.setattr(assistant, "make_chat", fake_make_chat)
    token = "ghp_" + "a" * 36
    answer(None, scanned_review(), [{"role": "user", "content": f"my token is {token}"}])
    assert token not in seen["history"][-1]["content"]


def test_api_chat_without_files_records_audit(scripted_chat, _isolated_audit_log):
    scripted_chat(("Give me a GitHub link to scan.", []))
    r = client.post("/api/chat", json={"messages": [{"role": "user", "content": "hello"}]})
    assert r.status_code == 200, r.text
    assert r.json()["analysis"] is None
    (entry,) = _isolated_audit_log.entries(event="chat")
    assert entry["prompt_version"] == assistant.PROMPT_VERSION and entry["detail"]["question"] == "hello"


def test_api_chat_with_unknown_fix_job(scripted_chat):
    scripted_chat(("", [("fix_status", {})]), ("none yet", []))
    r = client.post("/api/chat", json={"messages": [{"role": "user", "content": "status?"}], "files": FILES,
                                       "fix_job_id": "deadbeef"})
    assert r.status_code == 200 and r.json()["reply"] == "none yet"
