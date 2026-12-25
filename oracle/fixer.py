"""Emulator-verified fixer.

Input: a file and its cloud-smell findings, plus the benchmark task whose
tests define correct behaviour. For each function with a finding, the LLM
gets the smell context and that function's code (a small slice, not the whole
file) and returns a rewritten function. The patch is applied in a temporary
copy and judged by the oracle; if it is rejected, the LLM is asked again with
the rejection reason, up to max_attempts times. Only accepted fixes are
returned as applicable, with before/after call counts as evidence.
"""

from __future__ import annotations

import ast
import difflib
import shutil
import tempfile
import textwrap
from dataclasses import dataclass, field
from pathlib import Path

from cloudsmell_polyglot.catalog import explain
from cloudsmell_polyglot.engine import scan
from cloudsmell_polyglot.models import Finding

from .emulator import Emulator
from .harness import RunResult, run_tests_and_count_calls
from .llm import LLM, LLMError, extract_code
from .oracle import decide

FIXABLE_RULES = ("CS-001",)  # v1: N+1 only

SYSTEM_PROMPT = """\
You fix cloud cost problems ("cloud smells") in Python AWS code that uses boto3.
You get one function and the smells found in it. Rewrite the function so it
makes fewer cloud API calls while keeping exactly the same behaviour, return
value and signature. Prefer the service's batch APIs.

Rules:
- Return only the complete rewritten function in one ```python code block.
- Keep the function name, parameters and decorators.
- You may use names already defined or imported in the module (listed in the
  module context). If you need another import, import it inside the function.
- Respect service limits (for example DynamoDB batch_get_item takes at most
  100 keys per request and may return UnprocessedKeys; SQS send_message_batch
  takes at most 10 entries and may return Failed entries).
"""


@dataclass
class Attempt:
    number: int
    accepted: bool
    reason: str
    call_count: int | None = None
    tests_pass: bool | None = None
    smells_after: int | None = None  # fixable findings left in the patched file (evidence only)


@dataclass
class FixResult:
    accepted: bool
    reason: str
    file: str
    findings: list[Finding]
    attempts: list[Attempt] = field(default_factory=list)
    before: RunResult | None = None
    after: RunResult | None = None
    diff: str = ""
    fixed_source: str | None = None

    def to_dict(self) -> dict:
        return {
            "accepted": self.accepted,
            "reason": self.reason,
            "file": self.file,
            "findings": [f.to_dict() for f in self.findings],
            "attempts": [vars(a) for a in self.attempts],
            "evidence": {
                "before": self.before.to_dict() if self.before else None,
                "after": self.after.to_dict() if self.after else None,
            },
            "diff": self.diff,
        }


@dataclass
class _Slice:
    name: str
    start: int  # first line, including decorators (1-based)
    end: int  # last line (1-based, inclusive)
    indent: str
    source: str
    findings: list[Finding]


def _enclosing_function(tree: ast.Module, line: int) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    best = None
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.lineno <= line <= node.end_lineno:
            if best is None or node.lineno > best.lineno:
                best = node
    return best


def _slices(source: str, findings: list[Finding]) -> list[_Slice]:
    tree = ast.parse(source)
    lines = source.splitlines(keepends=True)
    by_func: dict[int, _Slice] = {}
    for f in findings:
        fn = _enclosing_function(tree, f.line)
        if fn is None:
            raise ValueError(f"line {f.line}: finding is not inside a function; v1 fixes functions only")
        if id(fn) not in by_func:
            start = min([fn.lineno] + [d.lineno for d in fn.decorator_list])
            text = "".join(lines[start - 1:fn.end_lineno])
            indent = lines[start - 1][: len(lines[start - 1]) - len(lines[start - 1].lstrip())]
            by_func[id(fn)] = _Slice(fn.name, start, fn.end_lineno, indent, textwrap.dedent(text), [])
        by_func[id(fn)].findings.append(f)
    return sorted(by_func.values(), key=lambda s: s.start)


def _module_context(source: str) -> str:
    """Imports and module-level assignments, so the LLM knows what names exist."""
    tree = ast.parse(source)
    keep = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom, ast.Assign, ast.AnnAssign))]
    return "\n".join(ast.get_source_segment(source, n) for n in keep)


def _prompt(s: _Slice, module_context: str, feedback: str | None) -> str:
    rules = {f.rule_id for f in s.findings}
    smell_docs = "\n".join(
        f"- {r} {e['name']}: {e['description']} Fix hint: {e['fix_hint']}" for r in sorted(rules) for e in [explain(r)]
    )
    found = "\n".join(f"- line {f.line - s.start + 1} of the function: {f.rule_id} {f.message}" for f in s.findings)
    numbered = "".join(f"{i:>4} | {line}" for i, line in enumerate(s.source.splitlines(keepends=True), 1))
    parts = [
        f"Smells to fix:\n{smell_docs}",
        f"Findings in function `{s.name}`:\n{found}",
        f"Module context (imports and module-level names):\n```python\n{module_context}\n```",
        f"Function to rewrite (line numbers for reference only):\n```\n{numbered}```",
    ]
    if feedback:
        parts.append(f"Your previous rewrite was rejected:\n{feedback}\nFix the problem and return the whole function again.")
    return "\n\n".join(parts)


def _validate(code: str, name: str) -> str:
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        raise ValueError(f"the rewritten function does not parse: {e}") from e
    funcs = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    if len(funcs) != 1 or funcs[0].name != name:
        raise ValueError(f"expected exactly one function named '{name}' in the response")
    return code


def _apply(source: str, replacements: list[tuple[_Slice, str]]) -> str:
    lines = source.splitlines(keepends=True)
    for s, code in sorted(replacements, key=lambda r: r[0].start, reverse=True):
        new = textwrap.indent(code, s.indent) if s.indent else code
        lines[s.start - 1:s.end] = [new if new.endswith("\n") else new + "\n"]
    return "".join(lines)


def fix_file(
    file_path: Path,
    findings: list[Finding],
    task_dir: Path,
    emulator: Emulator,
    llm: LLM,
    max_attempts: int = 3,
) -> FixResult:
    """Fix CS-001 findings in file_path; accept only if the oracle accepts."""
    file_path = Path(file_path).resolve()
    code_dir = file_path.parent
    fixable = [f for f in findings if f.rule_id in FIXABLE_RULES]
    result = FixResult(False, "", str(file_path), fixable)
    if not fixable:
        result.reason = f"no fixable findings (v1 fixes {', '.join(FIXABLE_RULES)})"
        return result

    source = file_path.read_text()
    slices = _slices(source, fixable)
    context = _module_context(source)
    result.before = run_tests_and_count_calls(task_dir, code_dir, emulator)

    feedback: dict[str, str] = {}
    for n in range(1, max_attempts + 1):
        try:
            replacements = []
            for s in slices:
                response = llm(SYSTEM_PROMPT, _prompt(s, context, feedback.get(s.name)))
                replacements.append((s, _validate(extract_code(response), s.name)))
        except (LLMError, ValueError) as e:
            result.attempts.append(Attempt(n, False, str(e)))
            feedback = {s.name: str(e) for s in slices}
            if isinstance(e, LLMError):
                break
            continue

        patched = _apply(source, replacements)
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp, "code")
            shutil.copytree(code_dir, work, ignore=shutil.ignore_patterns("__pycache__"))
            (work / file_path.name).write_text(patched)
            after = run_tests_and_count_calls(task_dir, work, emulator)
            remaining = [f for f in scan([str(work / file_path.name)]) if f.rule_id in FIXABLE_RULES]

        accepted, reason = decide(result.before, after)
        result.attempts.append(Attempt(n, accepted, reason, after.call_count, after.tests_pass, len(remaining)))
        if accepted:
            result.accepted, result.reason, result.after = True, reason, after
            result.fixed_source = patched
            result.diff = "".join(difflib.unified_diff(
                source.splitlines(keepends=True), patched.splitlines(keepends=True),
                fromfile=f"a/{file_path.name}", tofile=f"b/{file_path.name}",
            ))
            return result
        detail = reason
        if not after.tests_pass:
            detail += f"\nTest output (tail):\n{after.output[-1500:]}"
        feedback = {s.name: detail for s in slices}

    result.reason = result.attempts[-1].reason if result.attempts else "no attempts made"
    return result
