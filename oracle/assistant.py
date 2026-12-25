"""The CloudCostGuard agent in the website's chatbot.

The browser sends the conversation, the scanned files, the user's ratings and
(when there is one) the current fix job. The server scans the files again, so
the chatbot always sees the same findings and waivers as the website, and the
model answers with tools that return the SAME facts the website shows
(oracle/agent: knowledge cards, reliability figures, fix reports, audit trail):

- explain_finding, reliability, scope, fix_status, audit_trail, show_code,
  explain_rule: read-only, answered here from the agent's data;
- scan_repository: scans a GitHub link on the server (read-only, no AI) and
  loads it into the page, so follow-up questions are about that scan;
- rate_findings: the user's own review of a finding (correct / false positive);
- propose_fix, propose_exclude / propose_include: returned as proposals; nothing
  happens until the user presses Confirm on the page. A fix is only proposed:
  committing and opening a pull request need a second approval on the
  Commit & PR page, and nothing is ever merged.

The model never sees whole files: it gets the finding list, and code comes on
demand (a few lines around one finding) with secrets replaced. Numbers it may
quote come only from these tools.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Callable

from cloudsmell_polyglot.catalog import explain
from cloudsmell_polyglot.config import LLMConfig

from .agent import core, knowledge, reliability
from .agent.redact import LLM_DATA_POLICY, redact
from .llm import ChatSession, make_chat, sum_usage

PROMPT_VERSION = "review-chat/2026-12-09"

MAX_TOOL_ROUNDS = 4       # model turns per user message
MAX_LISTED = 150          # findings listed in the prompt; more are summarised
SNIPPET_CONTEXT = 6       # lines shown on each side of a finding

VERDICTS = {"correct": "correct", "false_positive": "false positive"}
MAX_TOOL_CHARS = 12_000   # a tool result longer than this is cut (keeps prompts small)
CARD_PARTS = {"evidence": ("finding",), "why": ("rationale",), "fix": ("remediation",),
              "impact": ("production_impact",), "reliability": ("reliability",)}


@dataclass
class AgentHooks:
    """What the chat can reach outside the browser's files (set by the API; None = not available)."""
    scan_repository: Callable[[str], dict] | None = None   # GitHub URL -> scan result (api.app.scan_github)
    fix_report: Callable[[], dict | None] | None = None    # the current fix job's agent report
    fix_job_id: str | None = None
    audit_entries: Callable[..., list[dict]] | None = None  # AuditLog.entries
    analysis: str | None = None                             # analysis id of the current scan

SYSTEM = """\
You are the CloudCostGuard agent in the website's chat. CloudCostGuard finds
"cloud smells" (cloud SDK usage that wastes API calls, time and money) with
static rules: CS-001 N+1 calls in a loop, CS-003 missing pagination, CS-004 a
client created per call. Static rules decide what is a finding; you explain the
findings, answer questions and propose fixes. The website shows the same facts.

How to answer:
- For any finding use the website's flow and headings, short and plain:
  **Finding** (what the agent shows, where, and its basis: a static rule, not AI)
  -> **SOT** (source of truth: why it matters, in one or two sentences, and the
  rule/documentation it is based on) -> **What to Fix** (what the agent will
  change and how, what to expect in production, and the basis) -> **Results**
  (**Scan accuracy**: how often a finding of this rule is a real problem, as a
  one-line calculation from explain_finding, e.g. "10 ÷ 26 = 38.5%"; then
  **Estimated fix**: the chance this finding gets fixed, from how past fixes of
  the same rule went, as a one-line calculation, e.g. "23 ÷ 30 = 76.7%", or
  "manual fix" when it is not fixed automatically; after a fix, also the result
  of the user's own fix, e.g. "3 ÷ 3 = 100% of the findings were gone when the
  fixed file was checked again", and its checks). Get these from
  explain_finding and fix_status; do not make them up.
- Numbers (precision, fix success, API calls, counts) must come from tool results
  or the context below. Never invent a percentage or a score. Say what a number
  measures and how (reliability gives the method). Detection precision and fix
  quality are different measures; never merge them into one "accuracy".
- Never promise dollar savings. Say the effects are expected, not measured, and
  that staging and production metrics are needed to confirm them.
- A finding in test code is usually low impact; say so when it applies.
- Fixes: you only propose. propose_fix shows a Confirm button; the fix runs only
  after the user confirms. Committing and opening a pull request need a second
  approval (Proceed for PR, then Raise PR). Nothing is merged or deployed.
- Verification: after a fix, use fix_status. On the website, fixes are checked
  by re-scan only; tests are never run on the server, so say "not verified by
  tests" unless fix_status reports test results.
- "Your review" (user's thumbs up/down) is the user's own judgement, not the
  tool's accuracy; report it as such.
- When the user wants findings ignored, call propose_exclude with their reason;
  to bring waived findings back, propose_include. Both need Confirm.
- To scan a GitHub repository, call scan_repository with its URL.
- Refer to findings by ID, file and line (e.g. F3, app.py:12). Be brief: a few
  sentences or a short list. Use show_code before judging code you have not seen.
"""

_FID = {"finding_id": {"type": "string", "description": "A finding ID such as F1"}}
TOOLS = [
    {"name": "explain_finding",
     "description": "The agent's explanation of one finding: evidence, why it matters, what to fix, production "
                    "impact and reliability. Use it before explaining or recommending anything about a finding.",
     "parameters": {"type": "object", "properties": {**_FID, "part": {
         "type": "string", "enum": ["all", "evidence", "why", "fix", "impact", "reliability"],
         "description": "Which part to return (default all)"}}, "required": ["finding_id"]}},
    {"name": "show_code", "description": "Show the code around a finding (a few numbered lines).",
     "parameters": {"type": "object", "properties": _FID, "required": ["finding_id"]}},
    {"name": "explain_rule", "description": "Describe a cloud smell rule and how it is fixed.",
     "parameters": {"type": "object", "properties": {
         "rule_id": {"type": "string", "description": "e.g. CS-001"}}, "required": ["rule_id"]}},
    {"name": "reliability",
     "description": "Measured reliability with how each number is calculated: detection precision (overall, per "
                    "rule, per language, test vs non-test code) and fix quality on the benchmark.",
     "parameters": {"type": "object", "properties": {
         "rule_id": {"type": "string", "description": "Optional rule, e.g. CS-001"},
         "finding_id": {"type": "string", "description": "Optional finding: figures for its rule and language"}}}},
    {"name": "scope", "description": "What the agent supports (languages, rules, limits, out of scope), what is "
                                     "sent to the LLM, the approval rules and the .cloudcostguard.yml options.",
     "parameters": {"type": "object", "properties": {}}},
    {"name": "scan_repository",
     "description": "Scan a public GitHub repository (or a folder of it) and load the result into the page. "
                    "Read-only; no code is run and no AI is used for detection.",
     "parameters": {"type": "object", "properties": {
         "url": {"type": "string", "description": "https://github.com/owner/repo[/tree/branch/folder]"}},
         "required": ["url"]}},
    {"name": "propose_fix",
     "description": "Propose generating fixes with the LLM for the current scan. Shows a Confirm button; nothing "
                    "runs until the user confirms. The fix covers every finding that is not waived.",
     "parameters": {"type": "object", "properties": {
         "reason": {"type": "string", "description": "One line on what will be fixed"}}}},
    {"name": "fix_status",
     "description": "The current fix: per finding whether it was fixed, the proposed diff, the AI's explanation "
                    "of the change, and what was verified (re-scan, tests, API calls).",
     "parameters": {"type": "object", "properties": {
         **_FID, "include_diff": {"type": "boolean", "description": "Include the diff (default true)"}}}},
    {"name": "audit_trail", "description": "Audit records (recommendation, fix, verification, approval) for a "
                                           "finding or for the current scan.",
     "parameters": {"type": "object", "properties": _FID}},
    {"name": "rate_findings", "description": "Record the user's own review of findings: correct, false_positive, or clear.",
     "parameters": {"type": "object", "properties": {
         "finding_ids": {"type": "array", "items": {"type": "string"}},
         "verdict": {"type": "string", "enum": ["correct", "false_positive", "clear"]}},
         "required": ["finding_ids", "verdict"]}},
    {"name": "propose_exclude",
     "description": "Propose waivers that exclude findings from scans and fixes. Applied only after the user confirms.",
     "parameters": {"type": "object", "properties": {
         "finding_ids": {"type": "array", "items": {"type": "string"}},
         "reason": {"type": "string", "description": "Why these findings are accepted, in the user's words"},
         "whole_file": {"type": "boolean",
                        "description": "Waive the rule for the whole file instead of just these lines (default false)"}},
         "required": ["finding_ids", "reason"]}},
    {"name": "propose_include",
     "description": "Propose removing waivers so their findings count again. Applied only after the user confirms.",
     "parameters": {"type": "object", "properties": {
         "waiver_ids": {"type": "array", "items": {"type": "string"}, "description": "Waiver IDs such as K1"}},
         "required": ["waiver_ids"]}},
]


def finding_key(f: dict) -> str:
    """Stable key of a finding within a session (the page stores ratings under it)."""
    return f"{f['file']}:{f['line']}:{f['rule_id']}"


@dataclass
class Review:
    """What the assistant knows about the current scan."""
    files: dict[str, str]
    findings: list[dict]          # current findings (scan result "findings")
    waived: list[dict]            # waived findings (scan result "waived")
    waivers: list[dict]           # waiver entries (scan result "waivers")
    ratings: dict[str, str] = field(default_factory=dict)
    hooks: AgentHooks = field(default_factory=AgentHooks)

    def __post_init__(self):
        self._index()

    def load(self, scan: dict, files: dict[str, str]) -> None:
        """Replace the review with a new scan (scan_repository); ratings belong to the old scan."""
        self.files, self.findings = files, scan["findings"]
        self.waived, self.waivers = scan.get("waived") or [], scan.get("waivers") or []
        self.ratings = {}
        self._index()

    def card(self, fid: str) -> dict | None:
        f = self.ids.get(fid)
        return knowledge.card(f, self.files.get(f["file"]), fid=fid) if f else None

    def _index(self):
        self.ids: dict[str, dict] = {}
        for n, f in enumerate(self.findings, 1):
            self.ids[f"F{n}"] = f
        for n, f in enumerate(self.waived, 1):
            self.ids[f"W{n}"] = f
        self.waiver_ids = {f"K{n}": w for n, w in enumerate(self.waivers, 1)}

    def accuracy(self) -> dict:
        """The user's own review (thumbs up/down) of the current findings; not the tool's measured accuracy."""
        keys = {finding_key(f) for f in self.findings}
        rated = {k: v for k, v in self.ratings.items() if k in keys and v in VERDICTS}
        correct = sum(1 for v in rated.values() if v == "correct")
        return {"rated": len(rated), "correct": correct, "false_positive": len(rated) - correct,
                "unrated": len(keys) - len(rated),
                "percent": round(100 * correct / len(rated)) if rated else None}

    def context(self) -> str:
        acc = self.accuracy()
        lines = ["Current scan:"]
        if not self.findings and not self.waived and not self.files:
            lines.append("No scan is loaded. The user can scan a folder on the Scan page, or give a GitHub link "
                         "(scan_repository).")
        lines.append(f"{len(self.findings)} finding(s), {len(self.waived)} waived, {len(self.waivers)} waiver(s).")
        if self.hooks.fix_job_id:
            lines.append("A fix has been generated for this scan; fix_status shows it.")
        if acc["percent"] is None:
            lines.append(f"Your review: no findings rated yet ({acc['unrated']} unrated).")
        else:
            lines.append(f"Your review (the user's own ratings, not a measured accuracy): {acc['percent']}% marked correct "
                         f"({acc['correct']} correct, {acc['false_positive']} false positive, {acc['unrated']} unrated).")
        lines.append("\nFindings (ID | file:line | rule severity | message | user's rating):")
        for fid, f in list((k, v) for k, v in self.ids.items() if k.startswith("F"))[:MAX_LISTED]:
            rating = VERDICTS.get(self.ratings.get(finding_key(f), ""), "not rated")
            lines.append(f"{fid} | {f['file']}:{f['line']} | {f['rule_id']} {f['severity']} | {f['message']} | {rating}")
        if len(self.findings) > MAX_LISTED:
            lines.append(f"... and {len(self.findings) - MAX_LISTED} more not listed.")
        if self.waived:
            lines.append("\nWaived findings (ID | file:line | rule | reason):")
            lines += [f"{fid} | {f['file']}:{f['line']} | {f['rule_id']} | {f['reason']}"
                      for fid, f in self.ids.items() if fid.startswith("W")][:MAX_LISTED]
        if self.waivers:
            lines.append("\nWaivers (ID | file | rule | line | reason):")
            lines += [f"{kid} | {w['file']} | {w['rule']} | {w['line'] if w['line'] is not None else 'all lines'} | {w['reason']}"
                      for kid, w in self.waiver_ids.items()]
        return "\n".join(lines)

    def snippet(self, f: dict) -> str:
        source = self.files.get(f["file"])
        if source is None:
            return f"The source of {f['file']} is not available."
        lines = source.splitlines()
        lo, hi = max(f["line"] - SNIPPET_CONTEXT, 1), min(f["line"] + SNIPPET_CONTEXT, len(lines))
        width = len(str(hi))
        body = "\n".join(f"{'>' if n == f['line'] else ' '} {n:>{width}} | {lines[n - 1]}" for n in range(lo, hi + 1))
        return f"{f['file']} lines {lo}-{hi}:\n{redact(body).text}"


@dataclass
class Reply:
    text: str
    actions: list[dict]
    usage: dict


def _dump(obj) -> str:
    text = json.dumps(obj, ensure_ascii=False, default=str)
    return text if len(text) <= MAX_TOOL_CHARS else text[:MAX_TOOL_CHARS] + " ...(cut)"


def _compact_reliability(summary: dict) -> dict:
    """The overall figures without the per rule-and-language table (ask with a rule_id for that)."""
    det = dict(summary.get("detection") or {})
    det.pop("by_rule_language", None)
    fix = summary.get("fix") or {}
    return {"detection_precision": det,
            "fix_quality": {k: v for k, v in fix.items() if k == "overall" or not isinstance(v, dict)} | {
                "by_rule": {r: (v.get("tests_pass") if isinstance(v, dict) else v)
                            for r, v in fix.items() if r != "overall"}},
            "principles": summary.get("principles"),
            "more": "Call reliability with a rule_id or finding_id for per-language figures."}


def _redact_card(card: dict) -> dict:
    """The card's code snippet with secrets replaced (the card is sent to the LLM)."""
    snip = ((card.get("finding") or {}).get("evidence") or {}).get("snippet")
    if snip:
        card["finding"]["evidence"]["snippet"] = {
            **snip, "lines": [{"n": ln["n"], "text": redact(ln["text"]).text} for ln in snip["lines"]]}
    return card


def _finding_ref(f: dict) -> dict:
    return {"key": finding_key(f), "file": f["file"], "line": f["line"], "rule_id": f["rule_id"]}


def _run_tool(review: Review, name: str, args: dict, actions: list[dict]) -> str:
    """Execute one tool call; returns the text the model sees. Action tools append to `actions`."""
    ids = [str(i).strip().upper() for i in args.get("finding_ids") or [] if str(i).strip()]
    fid = str(args.get("finding_id") or "").strip().upper()
    if name == "explain_finding":
        c = review.card(fid)
        if c is None:
            return "Unknown finding ID."
        part = args.get("part") or "all"
        keys = CARD_PARTS.get(part, ("finding", "rationale", "remediation", "production_impact", "reliability"))
        out = {k: c[k] for k in ("id", "rule_id", "rule_name", "severity", "file", "line", "message")}
        out.update({k: c[k] for k in keys})
        return _dump(_redact_card(out))
    if name == "reliability":
        f = review.ids.get(fid)
        rule = (f or {}).get("rule_id") or str(args.get("rule_id") or "").strip().upper() or None
        path = (f or {}).get("file")
        if rule:
            return _dump({"detection_precision": reliability.detection(rule, path),
                          "fix_quality": reliability.fix_quality(rule, path),
                          "note": "Detection precision and fix quality are separate measures."})
        return _dump(_compact_reliability(reliability.summary()))
    if name == "scope":
        return _dump({"scope": knowledge.scope(), "llm_data": LLM_DATA_POLICY, "approval": core.APPROVAL,
                      "flow": core.FLOW})
    if name == "scan_repository":
        if review.hooks.scan_repository is None:
            return "Scanning a repository is not available here."
        url = str(args.get("url") or "").strip()
        try:
            result = review.hooks.scan_repository(url)
        except Exception as e:  # HTTPException / GitHubError: tell the model, it tells the user
            return f"The scan failed: {getattr(e, 'detail', None) or e}"
        review.load(result, {f["path"]: f["content"] for f in result.get("files", [])})
        review.hooks.fix_job_id, review.hooks.fix_report = None, None
        actions.append({"type": "scan_loaded", "url": url, "result": result})
        repo = result.get("repository") or {}
        return (f"Scanned {repo.get('owner')}/{repo.get('repo')} ({result['summary'].get('files_scanned')} files): "
                f"{len(review.findings)} finding(s), {len(review.waived)} waived. The page now shows this scan.\n\n"
                + review.context())
    if name == "propose_fix":
        open_ = [f for f in review.findings]
        if not open_:
            return "Nothing to fix: the current scan has no open findings."
        reason = " ".join(str(args.get("reason") or "").split()) or f"Fix {len(open_)} finding(s)"
        by_rule: dict[str, int] = {}
        for f in open_:
            by_rule[f["rule_id"]] = by_rule.get(f["rule_id"], 0) + 1
        actions.append({"type": "fix", "reason": reason, "findings": len(open_), "by_rule": by_rule,
                        "files": len({f["file"] for f in open_})})
        return (f"Proposed a fix for {len(open_)} finding(s). It runs only after the user presses Confirm. "
                "The LLM receives the files with findings (secrets replaced), the findings and the fix guidance.")
    if name == "fix_status":
        report = review.hooks.fix_report() if review.hooks.fix_report else None
        if not report:
            return "No fix has been generated for this scan yet (propose_fix proposes one)."
        items = report["items"]
        if fid and fid in review.ids:
            f = review.ids[fid]
            items = [i for i in items if (i["file"], i["line"], i["rule_id"]) == (f["file"], f["line"], f["rule_id"])]
        diff = args.get("include_diff", True)
        out = [{"file": i["file"], "line": i["line"], "rule_id": i["rule_id"], "status": i["status"],
                "expected_change": (i["explanation"] or {}).get("expected_change"),
                "ai_explanation": (i["explanation"] or {}).get("ai"), "not_fixed_reason": i["not_fixed_reason"],
                "verification": i["verification"], **({"diff": redact(i["diff"]).text} if diff and i["diff"] else {})}
               for i in items[:20]]
        return _dump({"summary": report["summary"], "model": report.get("model"),
                      "prompt_version": report.get("prompt_version"), "items": out,
                      "more": max(len(items) - 20, 0),
                      "next_step": "Review the diff on the Fix page; committing needs approval on Commit & PR."})
    if name == "audit_trail":
        if review.hooks.audit_entries is None:
            return "The audit trail is not available here."
        f = review.ids.get(fid)
        kw = {"file": f["file"], "rule_id": f["rule_id"]} if f else {"analysis": review.hooks.analysis}
        entries = review.hooks.audit_entries(limit=40, **kw)
        if f:
            entries = [e for e in entries if e.get("line") in (None, f["line"])]
        if review.hooks.fix_job_id and not f:
            entries += review.hooks.audit_entries(fix_job=review.hooks.fix_job_id, limit=40)
        slim = [{k: ({**e, **(e.get("detail") or {})}).get(k)
                 for k in ("at", "event", "file", "line", "rule_id", "model", "prompt_version", "status", "action",
                           "surface", "fix_job", "verification")} for e in entries[:40]]
        return _dump({"entries": [{k: v for k, v in e.items() if v is not None} for e in slim],
                      "where": "data/audit.jsonl on the server; the Audit page shows it"})
    if name == "show_code":
        f = review.ids.get(str(args.get("finding_id", "")).strip().upper())
        return review.snippet(f) if f else "Unknown finding ID."
    if name == "explain_rule":
        try:
            e = explain(str(args.get("rule_id", "")).strip().upper())
        except KeyError:
            return "Unknown rule ID."
        return json.dumps({k: e.get(k) for k in ("rule_id", "name", "severity", "description", "fix_hint", "limitations")})
    if name == "rate_findings":
        verdict = args.get("verdict")
        found = [review.ids[i] for i in ids if i in review.ids and i.startswith("F")]
        if verdict not in (*VERDICTS, "clear") or not found:
            return "Nothing recorded: give current finding IDs (F...) and a verdict."
        actions.append({"type": "rate", "verdict": verdict, "findings": [_finding_ref(f) for f in found]})
        for f in found:  # later tool calls in this turn see the new ratings
            if verdict == "clear":
                review.ratings.pop(finding_key(f), None)
            else:
                review.ratings[finding_key(f)] = verdict
        acc = review.accuracy()
        return f"Recorded {len(found)} rating(s). Your review: {acc['percent']}% of {acc['rated']} rated finding(s) marked correct." \
            if acc["percent"] is not None else f"Cleared {len(found)} rating(s)."
    if name == "propose_exclude":
        reason = " ".join(str(args.get("reason") or "").split())
        found = [review.ids[i] for i in ids if i in review.ids and i.startswith("F")]
        if not found or not reason:
            return "Nothing proposed: give current finding IDs (F...) and a reason."
        whole = bool(args.get("whole_file"))
        waivers, seen = [], set()
        for f in found:
            w = {"file": f["file"], "rule": f["rule_id"], "line": None if whole else f["line"], "reason": reason}
            if (w["file"], w["rule"], w["line"]) not in seen:
                seen.add((w["file"], w["rule"], w["line"]))
                waivers.append(w)
        actions.append({"type": "exclude", "reason": reason, "waivers": waivers,
                        "findings": [_finding_ref(f) for f in found]})
        return f"Proposed {len(waivers)} waiver(s); the user must press Confirm on the page for them to apply."
    if name == "propose_include":
        wids = [str(i).strip().upper() for i in args.get("waiver_ids") or []]
        found = [review.waiver_ids[i] for i in wids if i in review.waiver_ids]
        if not found:
            return "Nothing proposed: give waiver IDs (K...)."
        actions.append({"type": "include", "waivers": found})
        return f"Proposed removing {len(found)} waiver(s); the user must press Confirm on the page."
    return f"Unknown tool: {name}"


def answer(cfg: LLMConfig, review: Review, history: list[dict], *, session: ChatSession | None = None) -> Reply:
    """Answer the last user message of `history` ([{role, content}]), calling tools as needed.
    Secrets typed into the chat (keys, tokens, connection strings) are replaced before the LLM sees them."""
    history = [{**m, "content": redact(m["content"]).text} if m["role"] == "user" else m for m in history]
    chat = session or make_chat(cfg, SYSTEM + "\n" + review.context(), history, TOOLS)
    actions: list[dict] = []
    text = ""
    for _ in range(MAX_TOOL_ROUNDS):
        step = chat.step()
        text = step["text"] or text
        if not step["tool_calls"]:
            break
        chat.add_tool_results([(c["id"], _run_tool(review, c["name"], c["args"], actions)) for c in step["tool_calls"]])
    else:
        # Out of rounds while still calling tools: one last turn would be another paid call; summarise instead.
        if not text:
            text = "I recorded what I could; please ask again if something is missing."
    if not text and actions:
        text = "Done. See the changes below."
    return Reply(text=text.strip(), actions=actions, usage=sum_usage(chat.usage))
