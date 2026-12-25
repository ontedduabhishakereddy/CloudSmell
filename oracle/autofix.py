"""Fix every cloud smell in a set of source files ("Fix All Errors & Warnings").

For each file with findings, the LLM gets the whole file (fixing CS-004 means
moving a client out of a function, so a function slice is not enough), the
smells found in it, and the fix guidance for those rules only. To keep token
cost down it answers with SEARCH/REPLACE edits (only the changed lines) rather
than the whole file; a whole file in a fenced block is still accepted, and if
its edits cannot be applied the next attempt asks for the whole file. Each
attempt is checked before it counts:

1. it must parse (Python's ast; tree-sitter for TypeScript);
2. it is re-scanned: an attempt that introduces a smell the file did not have
   is rejected, and the smells still present are fed back for the next attempt.

Up to `max_attempts` attempts per file; the best attempt (most smells fixed,
none introduced) is kept. Once an attempt has fixed something, a retry that
fixes nothing more ends the file early, since paying for further attempts
rarely helps (e.g. a smell with no batch API). Every issue ends as "fixed" or "not_fixed" with a
reason; nothing is dropped silently. The input files are never modified: the
result holds the original and the fixed content side by side.

This verifies fixes by re-scan, not by running tests: there are no tests for an
arbitrary repository. Benchmark tasks keep the stronger oracle check
(oracle/fixer.py: tests pass and API calls drop).
"""

from __future__ import annotations

import ast
import difflib
import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import PurePosixPath
from typing import Callable

from cloudsmell_polyglot.catalog import Rule, explain, load_catalog
from cloudsmell_polyglot.models import Finding
from cloudsmell_polyglot.plugins import PLUGINS
from cloudsmell_polyglot.plugins import csharp as _csharp
from cloudsmell_polyglot.plugins import java as _java
from cloudsmell_polyglot.plugins.typescript.analyzer import syntax_errors as _ts_syntax_errors

from .agent.redact import Redaction, redact, restore
from .fix_examples import examples_for
from .llm import LLM, LLMError

# Recorded with every fix in the audit trail; bump when SYSTEM_PROMPT, RULE_GUIDE or the prompt layout change.
PROMPT_VERSION = "fix-all/2026-12-09"

MAX_FILE_BYTES = 60_000  # larger files are reported as not fixable rather than sent to the LLM

READY_MESSAGE = "All possible fixes have been applied. Your code is ready to commit!"
NOTHING_FIXED_MESSAGE = "No fixes could be applied. See the reasons next to each issue."

SYSTEM_PROMPT = """\
You fix cloud cost problems ("cloud smells") in code that uses cloud SDKs
(Python boto3; TypeScript AWS SDK v3 / Azure SDK; Java AWS SDK v2 / Azure SDK;
C# AWS SDK for .NET / Azure SDK). You get one source file and the smells found
in it; fix every listed smell.

Rules:
- Keep behaviour the same: same exported names, function names, parameters,
  return values, error handling and side effects.
- Change only what is needed. Keep unrelated code and comments as they are.
- Do not add new third-party dependencies.

First write one line per smell you fixed, saying what you changed and why:
EXPLAIN <rule id> line <line>: <one sentence>
Then the edits, nothing else. Each edit is:
<<<<<<< SEARCH
exact lines copied from the file (enough to be unique)
=======
the new lines
>>>>>>> REPLACE
Use several small edits rather than one large one. Imports count as edits too.
"""

# Sent instead of the edit instructions when the whole file is wanted.
FULL_FILE_INSTRUCTION = ("Return the complete fixed file in one fenced code block (```python, ```typescript, ```java "
                         "or ```csharp), after the EXPLAIN lines and nothing else.")

# Fix guidance per rule; only the rules found in a file are sent with it.
RULE_GUIDE = {
    "CS-001": ("use the service's batch API and respect its limits and partial failures "
               "(DynamoDB BatchGetItem: 100 keys, UnprocessedKeys; BatchWriteItem: 25 items, UnprocessedItems; "
               "SQS SendMessageBatch / DeleteMessageBatch: 10 entries, Failed; S3 DeleteObjects: 1,000 keys, Errors; "
               "SNS PublishBatch: 10; Kinesis PutRecords: 500, FailedRecordCount; SSM GetParameters: 10 names; "
               "Cosmos DB: bulk operations / ReadManyItems). Batch APIs return results in any order: put them back in the "
               "caller's order (e.g. map by key) wherever the code returned or reported items in input order. "
               "If no batch API exists, restructure so one call covers many items."),
    "CS-003": "read every page, with the SDK's paginator or by following the continuation token until it is absent.",
    "CS-004": "create the client once at module level and reuse it.",
}

_FENCE = re.compile(r"```[\w+-]*[ \t]*\n(.*?)```", re.DOTALL)
_EXPLAIN = re.compile(r"^\W*EXPLAIN\W*(CS-\d{3})\W*(?:line\s*(\d+))?[\s*_]*[:\-–]\s*(.+?)\s*$", re.MULTILINE | re.IGNORECASE)


def parse_explanations(text: str) -> list[dict]:
    """The model's EXPLAIN lines: what it changed for each smell (written by the AI, shown as such)."""
    return [{"rule_id": r.upper(), "line": int(n) if n else None, "text": t.strip()[:400]}
            for r, n, t in _EXPLAIN.findall(text.split("<<<<<<<")[0].split("```")[0])][:20]


def extract_block(text: str) -> str:
    """The last fenced code block in a response (or the whole text if none)."""
    blocks = _FENCE.findall(text)
    return (blocks[-1] if blocks else text).strip("\n") + "\n"


_EDIT = re.compile(r"<{5,9} ?SEARCH[^\n]*\n(.*?)^={5,9}[ \t]*\n(.*?)^>{5,9} ?REPLACE[^\n]*$", re.DOTALL | re.MULTILINE)


def parse_edits(text: str) -> list[tuple[str, str]]:
    """The (search, replace) pairs of SEARCH/REPLACE edit blocks in a response."""
    return [(a, b) for a, b in _EDIT.findall(text)]


def _find(text: str, search: str) -> list[int]:
    starts, i = [], text.find(search)
    while i != -1:
        starts.append(i)
        i = text.find(search, i + 1)
    return starts


def apply_edits(source: str, edits: list[tuple[str, str]]) -> str:
    """Apply SEARCH/REPLACE edits in order; raises ValueError naming the edit that does not fit.

    The SEARCH text must occur exactly once. If it is not found as is, it is
    matched again ignoring trailing whitespace on each line.
    """
    text = source
    for n, (search, replace) in enumerate(edits, 1):
        if not search.strip():
            raise ValueError(f"edit {n} has an empty SEARCH part")
        hits = _find(text, search)
        if not hits:
            # Retry ignoring trailing whitespace (models often drop or add it).
            norm = "\n".join(line.rstrip() for line in text.split("\n"))
            s_norm = "\n".join(line.rstrip() for line in search.split("\n"))
            if len(_find(norm, s_norm)) == 1:
                text, search = norm, s_norm
                hits = _find(text, search)
        if not hits:
            first = search.strip().splitlines()[0][:80]
            raise ValueError(f"edit {n}: the SEARCH text was not found in the file (starts with: {first!r})")
        if len(hits) > 1:
            raise ValueError(f"edit {n}: the SEARCH text matches {len(hits)} places; include more surrounding lines")
        text = text[:hits[0]] + replace + text[hits[0] + len(search):]
    return text


def read_answer(text: str, base: str) -> str:
    """The new file from an LLM answer: SEARCH/REPLACE edits applied to `base`, or a whole fenced file."""
    edits = parse_edits(text)
    if edits:
        return apply_edits(base, edits)
    if _FENCE.search(text):
        return extract_block(text)
    raise ValueError("the answer had neither SEARCH/REPLACE edits nor a fenced code block")


_LANGUAGES = {".py": "python", ".java": "java", ".cs": "csharp"}

# Syntax checks for the tree-sitter languages: (1-based line, description) of the first errors.
_SYNTAX_CHECKS = {".ts": _ts_syntax_errors, ".tsx": _ts_syntax_errors, ".mts": _ts_syntax_errors,
                  ".cts": _ts_syntax_errors, ".java": _java.syntax_errors, ".cs": _csharp.syntax_errors}
_SYNTAX_NAMES = {".java": "Java", ".cs": "C#"}


def _language(path: str) -> str:
    return _LANGUAGES.get(PurePosixPath(path).suffix, "typescript")


def _key(f: Finding | "Issue") -> tuple[str, str]:
    # Line numbers move when code is rewritten; rule + message identify a smell.
    # The "inside <loop / handler>" part is dropped: moving the same call from a
    # for-loop into a .map() callback is the same smell, not a new one.
    return (f.rule_id, re.sub(r" inside .*$", "", f.message))


@dataclass
class Issue:
    id: int
    file: str
    line: int
    rule_id: str
    message: str
    severity: str
    status: str = "pending"  # pending | fixing | fixed | not_fixed
    reason: str | None = None


@dataclass
class FileFix:
    path: str
    original: str
    status: str = "pending"  # pending | fixing | fixed | partial | failed | skipped
    attempts: int = 0
    message: str | None = None
    fixed: str | None = None  # new content when at least one issue was fixed
    diff: str = ""
    redacted: list[str] = field(default_factory=list)  # kinds of secrets replaced before the code was sent to the LLM
    explanations: list[dict] = field(default_factory=list)  # the AI's EXPLAIN lines for the kept change


@dataclass
class AutoFixState:
    files: list[FileFix] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    current: str | None = None
    done: bool = False
    message: str | None = None
    verification: str = "rescan"

    def to_dict(self) -> dict:
        counts = Counter(i.status for i in self.issues)
        return {
            "files": [asdict(f) for f in self.files],
            "issues": [asdict(i) for i in self.issues],
            "current": self.current,
            "done": self.done,
            "message": self.message,
            "verification": self.verification,
            "summary": {
                "total": len(self.issues),
                "fixed": counts["fixed"],
                "not_fixed": counts["not_fixed"],
                "pending": counts["pending"] + counts["fixing"],
                "files_changed": sum(1 for f in self.files if f.fixed is not None),
            },
        }


def _prompt(path: str, source: str, findings: list[Finding], feedback: str | None, whole_file: bool = False,
            examples: bool = True, keep: list[Finding] | None = None) -> str:
    rules = sorted({f.rule_id for f in findings})
    docs = []
    for r in rules:
        e = explain(r)
        hint = RULE_GUIDE.get(r) or " ".join(x for x in (e.get("description"), e.get("fix_hint")) if x)
        docs.append(f"- {r} {e['name']}. Fix hint: {hint}")
    found = "\n".join(f"- line {f.line}: {f.rule_id} [{f.severity}] {f.message}" for f in sorted(findings))
    lang = _language(path)
    shots = examples_for(lang, rules) if examples and not whole_file else ""
    parts = [
        *([shots] if shots else []),
        "Smells to fix:\n" + "\n".join(docs),
        f"Findings in `{path}`:\n{found}",
        f"File `{path}`:\n```{lang}\n{source}```",
    ]
    if keep:
        parts.insert(-1, "Leave these as they are (the user excluded them from this fix; do not change that code):\n"
                     + "\n".join(f"- line {f.line}: {f.rule_id} {f.message}" for f in sorted(keep)))
    if feedback:
        parts.append(f"Your previous answer was not accepted:\n{feedback}")
    if whole_file:
        parts.append(FULL_FILE_INSTRUCTION)
    return "\n\n".join(parts)


def _check(code: str, path: str, original: str, rules: dict[str, Rule]) -> list[Finding]:
    """Findings in the rewritten file; raises ValueError if it does not parse."""
    if path.endswith(".py"):
        try:
            ast.parse(code)
        except SyntaxError as e:
            raise ValueError(f"the rewritten file does not parse: {e.msg} (line {e.lineno})") from None
    else:
        check = _SYNTAX_CHECKS.get(PurePosixPath(path).suffix)
        if check is not None and (errors := check(code, path)) and not check(original, path):
            where = "; ".join(f"line {line}: {what}" for line, what in errors)
            lang = _SYNTAX_NAMES.get(PurePosixPath(path).suffix, "TypeScript")
            raise ValueError(f"the rewritten file has {lang} syntax errors ({where})")
    return PLUGINS[PurePosixPath(path).suffix](code, path, rules)


def _new_smells(original: list[Finding], after: list[Finding]) -> list[Finding]:
    """Findings in `after` that the original file did not have."""
    left = Counter(_key(f) for f in original)
    new = []
    for f in after:
        if left[_key(f)]:
            left[_key(f)] -= 1
        else:
            new.append(f)
    return new


def fix_all(
    files: dict[str, str],
    llm: LLM,
    max_attempts: int = 3,
    on_update: Callable[[AutoFixState, str | None], None] | None = None,
    rules: dict[str, Rule] | None = None,
    waivers: list | None = None,
    examples: bool = True,
) -> AutoFixState:
    """Fix every finding in `files` ({path: source}); returns the final state.

    Findings matched by `waivers` (accepted exceptions, see config.Waiver) are
    left alone: they are neither sent to the LLM nor listed as issues.

    on_update(state, log_message) is called whenever progress changes, so a
    caller can show live progress. `examples` adds worked fix examples for the
    file's language and rules to the prompt (see fix_examples.py).
    """
    rules = rules or load_catalog()
    state = AutoFixState()

    def update(message: str | None = None) -> None:
        if on_update:
            on_update(state, message)

    found: dict[str, list[Finding]] = {}
    kept: dict[str, list[Finding]] = {}  # waived or removed by the user: must be left as they are
    for path, source in files.items():
        analyzer = PLUGINS.get(PurePosixPath(path).suffix)
        if analyzer is None:
            continue
        try:
            findings = analyzer(source, path, rules)
        except SyntaxError:
            continue
        if waivers:
            kept[path] = [f for f in findings if any(w.matches(path, f) for w in waivers)]
            findings = [f for f in findings if not any(w.matches(path, f) for w in waivers)]
        if findings:
            found[path] = sorted(findings)
            state.files.append(FileFix(path, source))
            state.issues += [Issue(len(state.issues) + 1, path, f.line, f.rule_id, f.message, f.severity)
                             for f in found[path]]
    update(f"{len(state.issues)} issue(s) in {len(state.files)} file(s) to fix")

    llm_error: str | None = None
    for ff in state.files:
        issues = [i for i in state.issues if i.file == ff.path]
        original_findings = found[ff.path]
        keep = kept.get(ff.path, [])
        keep_keys = Counter(_key(f) for f in keep)

        if llm_error:
            ff.status, ff.message = "failed", "not attempted: " + llm_error
            for i in issues:
                i.status, i.reason = "not_fixed", "not attempted: " + llm_error
            update()
            continue
        if len(ff.original.encode()) > MAX_FILE_BYTES:
            ff.status = "skipped"
            ff.message = f"file larger than {MAX_FILE_BYTES // 1000} KB; fix it by hand"
            for i in issues:
                i.status, i.reason = "not_fixed", ff.message
            update(f"Skipped {ff.path}: {ff.message}")
            continue

        state.current, ff.status = ff.path, "fixing"
        for i in issues:
            i.status = "fixing"
        update(f"Fixing {ff.path} ({len(issues)} issue(s))")

        best_code, best_after = None, original_findings
        base, base_findings = ff.original, original_findings
        feedback, last_problem = None, None
        whole_file = False  # switched on when edits could not be applied
        for n in range(1, max_attempts + 1):
            ff.attempts = n
            update(f"{ff.path}: attempt {n} of {max_attempts}")
            hidden: Redaction = redact(base)  # secrets never go into the prompt
            if hidden.count:
                ff.redacted = sorted(set(ff.redacted) | set(hidden.summary()))
            try:
                answer = restore(llm(SYSTEM_PROMPT, _prompt(ff.path, hidden.text, base_findings, feedback, whole_file,
                                                             examples, keep)), hidden)
            except LLMError as e:
                llm_error = f"LLM unavailable ({e})"
                last_problem = llm_error
                break
            try:
                code = read_answer(answer, base)
            except ValueError as e:
                last_problem = feedback = f"the edits could not be applied: {e}"
                whole_file = True
                update(f"{ff.path}: attempt {n} rejected: {last_problem}; asking for the whole file next")
                continue
            try:
                if code.strip() == base.strip():
                    if best_code is not None:
                        # The model returned the partly fixed file as it was: it has nothing more to offer.
                        update(f"{ff.path}: attempt {n} made no further changes; stopping to save tokens")
                        break
                    raise ValueError("the file came back unchanged")
                after = _check(code, ff.path, ff.original, rules)
                if keep_keys:
                    present = Counter(_key(f) for f in after)
                    touched = [f for f in keep if present[_key(f)] < keep_keys[_key(f)]]
                    if touched:
                        raise ValueError("you changed code the user excluded from this fix; leave it as it was:\n" + "\n".join(
                            f"- line {f.line}: {f.rule_id} {f.message}" for f in touched))
                    left = keep_keys.copy()  # the excluded findings are not issues of this fix
                    rest = []
                    for f in after:
                        if left[_key(f)]:
                            left[_key(f)] -= 1
                        else:
                            rest.append(f)
                    after = rest
            except ValueError as e:
                last_problem = feedback = str(e)
                update(f"{ff.path}: attempt {n} rejected: {e}")
                continue
            introduced = _new_smells(original_findings, after)
            if introduced:
                last_problem = feedback = "the rewrite introduced new smells:\n" + "\n".join(
                    f"- line {f.line}: {f.rule_id} {f.message}" for f in introduced)
                update(f"{ff.path}: attempt {n} rejected (introduced {len(introduced)} new smell(s))")
                continue
            if len(after) < len(best_after):
                best_code, best_after = code, after
                ff.explanations = parse_explanations(answer) + (ff.explanations if base != ff.original else [])
                base, base_findings = code, after  # build on the best version so far
            elif best_code is not None:
                # A retry that fixes nothing more rarely helps on the next try either
                # (e.g. no batch API exists); stop instead of paying for more attempts.
                update(f"{ff.path}: attempt {n} fixed nothing more; stopping to save tokens")
                break
            if not after:
                update(f"{ff.path}: all issues fixed")
                break
            last_problem = feedback = "these smells are still present:\n" + "\n".join(
                f"- line {f.line}: {f.rule_id} {f.message}" for f in after)
            update(f"{ff.path}: attempt {n} left {len(after)} issue(s)")

        still = Counter(_key(f) for f in best_after)
        for i in issues:
            if still[_key(i)]:
                still[_key(i)] -= 1
                i.status = "not_fixed"
                i.reason = (f"still present after {ff.attempts} attempt(s)" if best_code else
                            (last_problem or "no acceptable fix")).splitlines()[0]
            else:
                i.status = "fixed"
        if best_code is not None:
            ff.fixed = best_code
            ff.diff = "".join(difflib.unified_diff(
                ff.original.splitlines(keepends=True), best_code.splitlines(keepends=True),
                fromfile=f"a/{ff.path}", tofile=f"b/{ff.path}"))
            ff.status = "fixed" if not best_after else "partial"
            ff.message = None if not best_after else f"{len(best_after)} issue(s) could not be fixed"
        else:
            ff.status = "failed"
            ff.message = (last_problem or "no acceptable fix").splitlines()[0]
        update(f"{ff.path}: {ff.status}")

    state.current, state.done = None, True
    fixed = sum(1 for i in state.issues if i.status == "fixed")
    state.message = READY_MESSAGE if fixed else NOTHING_FIXED_MESSAGE
    update(f"Done: {fixed} of {len(state.issues)} issue(s) fixed")
    return state
