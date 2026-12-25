"""Turn a static finding into an explained recommendation, without an LLM.

For each finding the agent shows, in this order:

  Finding      what the rule matched, where, and the code around it (evidence)
  Rationale    why it matters: the rule's cloud impact on cost, latency,
               throttling and reliability, and how the service bills the call
  What to fix  the concrete change for this SDK operation and language (batch
               API and its limits, paginator, client reuse), with its basis
  Impact       what to expect in production, the risks and side effects, and
               what to measure in staging and production

Everything comes from smells/catalog.yaml (rules, impact, risks) and
smells/remediation.yaml (per-service batch APIs, limits, billing notes), so the
website, chatbot, CLI and MCP give the same answer for the same finding. The
LLM is only used later, to write a patch and to answer questions about these
facts.
"""

from __future__ import annotations

import math
import re
from functools import lru_cache
from pathlib import Path

import yaml

from . import reliability

ROOT = Path(__file__).resolve().parents[2]
SMELLS = ROOT / "smells"
if not (SMELLS / "remediation.yaml").is_file():  # installed wheel: the files are packaged next to the analyzer
    SMELLS = Path(__file__).resolve().parents[2] / "cloudsmell_polyglot"
SNIPPET_CONTEXT = 4
EXAMPLE_ITEMS = 1000  # item count used to illustrate a call-count formula (an example, not a measurement)

DISCLAIMER = ("These are expected effects from how the service works, not measurements of your system. Confirm "
              "them in staging and production with the metrics listed before relying on them. No dollar figure is "
              "given: savings depend on your traffic, data sizes, region and pricing plan.")

_CS001 = re.compile(r"^(?P<service>.+?) (?P<op>[\w.$]+) called inside (?P<where>.+)$")
_CS003 = re.compile(r"^(?P<service>.+?) (?P<op>[\w.$]+) called without pagination")
_CS004 = re.compile(r"^New (?P<label>.+?) created inside (?P<where>.+)$")
_LOOP = re.compile(r"^\s*(for|while|foreach|do)\b|\.(map|forEach|flatMap|filter|reduce|ForEach|Select|stream)\s*\(|"
                   r"Parallel\.ForEach|\bfor\s*\(|\bwhile\s*\(")


@lru_cache(maxsize=1)
def knowledge_version() -> str:
    """Hash of the two knowledge files, recorded with every recommendation in the audit trail."""
    import hashlib
    h = hashlib.sha256()
    for name in ("catalog.yaml", "remediation.yaml"):
        h.update((SMELLS / name).read_bytes())
    return h.hexdigest()[:12]


@lru_cache(maxsize=1)
def _catalog() -> dict:
    data = yaml.safe_load((SMELLS / "catalog.yaml").read_text(encoding="utf-8"))
    return {r["id"]: r for r in data["rules"]}


@lru_cache(maxsize=1)
def _remediation() -> dict:
    return yaml.safe_load((SMELLS / "remediation.yaml").read_text(encoding="utf-8"))


def _flat(text: str | None) -> str | None:
    return " ".join(text.split()) if text else text


def normalise_op(op: str, svc: dict | None = None) -> str:
    op = op.split(".")[-1]
    op = re.sub(r"(Command|Async)$", "", op)
    key = op.replace("_", "").lower()
    return ((svc or {}).get("aliases") or {}).get(key, key)


def _bare(op: str) -> str:
    """The operation without "Command"/"Async", first letter capital (ListObjectsV2Command -> ListObjectsV2)."""
    op = re.sub(r"(Command|Async)$", "", op.split(".")[-1])
    return op[:1].upper() + op[1:]


def _plural(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def service_for(name: str) -> tuple[str, dict] | tuple[None, None]:
    services = _remediation()["services"]
    low = name.strip().lower()
    for key, svc in services.items():
        if any(low == n.lower() for n in svc["names"]):
            return key, svc
    for key, svc in services.items():  # "DynamoDB Table" etc.
        if any(low.startswith(n.lower()) for n in svc["names"]):
            return key, svc
    return None, None


def parse(rule_id: str, message: str) -> dict:
    """Service, operation and context ("inside for-loop") from a finding message."""
    m = {"CS-001": _CS001, "CS-003": _CS003, "CS-004": _CS004}.get(rule_id)
    hit = m.match(message) if m else None
    return hit.groupdict() if hit else {}


def snippet(source: str | None, line: int, context: int = SNIPPET_CONTEXT) -> dict | None:
    if source is None:
        return None
    lines = source.splitlines()
    if not 1 <= line <= len(lines):
        return None
    lo, hi = max(line - context, 1), min(line + context, len(lines))
    return {"start": lo, "end": hi, "line": line, "lines": [{"n": n, "text": lines[n - 1]} for n in range(lo, hi + 1)]}


def _loop_line(source: str | None, line: int) -> int | None:
    """The nearest loop header above a CS-001 finding (evidence only; the detector already matched the loop)."""
    if source is None:
        return None
    lines = source.splitlines()
    for n in range(line, max(line - 40, 0), -1):
        if n <= len(lines) and _LOOP.search(lines[n - 1]):
            return n
    return None


def _join(*parts: str | None) -> str:
    return " ".join(p.strip() for p in parts if p)


# ---------------------------------------------------------------- per rule

def _cs001(parsed: dict, lang: str | None, source: str | None, line: int) -> tuple[dict, dict, list[str]]:
    svc_key, svc = service_for(parsed.get("service", ""))
    op = parsed.get("op", "the call")
    batch = svc.get("batch", {}).get(normalise_op(op, svc)) if svc else None
    where = "inside " + parsed.get("where", "a loop")
    loop = _loop_line(source, line)
    expected: list[str] = []
    if batch and batch.get("instead"):
        # Not a batch API: the same answer can be had with one call (restructure the loop).
        action = f"{batch['instead']}, instead of calling {op} {where}."
        steps = [f"Move the {op} call out of the loop.", f"{batch['instead']}."]
        if batch.get("note"):
            steps.append(_flat(batch["note"]))
        expected.append("One call (or one paged listing) instead of one call per loop iteration.")
    elif batch and batch.get("limit"):
        limit = batch["limit"]
        action = f"Replace the per-item {op} calls with {batch['api']}, up to {limit} items per call."
        steps = [
            f"Collect the items first, instead of calling {op} for each one {where}.",
            f"Send them in chunks of at most {limit} with {batch['api']}.",
        ]
        if batch.get("partial"):
            steps.append(f"Retry the items the response reports in {batch['partial']} until none are left "
                         "(with backoff), or they are silently lost.")
        if "order" not in (batch.get("note") or ""):
            steps.append("If the code returns or reports items in input order, map the batch results back by key.")
        calls = math.ceil(EXAMPLE_ITEMS / limit)
        expected.append(f"API calls for this loop: N items → ⌈N/{limit}⌉ batch calls (plus retries of unprocessed "
                        f"items). Example: {EXAMPLE_ITEMS:,} items → {_plural(calls, 'call')} instead of {EXAMPLE_ITEMS:,}.")
    elif batch and batch.get("api"):
        action = f"Replace the per-item {op} calls with {batch['api']}."
        steps = [f"Collect the items first, instead of calling {op} for each one {where}.",
                 f"Use {batch['api']}."]
        if batch.get("note"):
            steps.append(_flat(batch["note"]))
        expected.append("Fewer calls for this loop; how many depends on the data.")
    elif batch:
        action = f"{parsed.get('service')} has no batch form of {op}; reduce the calls another way or waive it."
        steps = [_flat(batch.get("note")) or "Restructure so one call covers many items, or accept the loop with a waiver."]
        expected.append("No batch API exists for this operation, so the request count cannot drop by batching; "
                        "concurrency can cut wall-clock time.")
    else:
        rule = _catalog()["CS-001"]
        action = "Use the service's batch API, or restructure so one call covers many items."
        steps = [_flat(rule.get("fix_hint"))]
        expected.append("Fewer calls if a batch API exists for this operation; check the service's API reference.")
    if batch:
        saves = batch.get("saves")
        expected.append({"requests": "Saves billed requests.", "both": "Saves billed requests and round trips.",
                         "latency": "Saves round trips and time; billed units per item stay the same.",
                         "none": "Request count and billed units stay the same."}.get(saves, ""))
        if batch.get("note") and batch.get("limit") and not batch.get("instead"):
            steps.append(_flat(batch["note"]))
    remediation = {
        "action": action, "steps": [s for s in steps if s],
        "batch": {k: (_flat(v) if isinstance(v, str) else v) for k, v in batch.items()} if batch else None,
        "basis": _join(
            f"Rule CS-001 matched {parsed.get('service', 'a cloud SDK')} {op} called {where}"
            + (f" (loop starts at line {loop})." if loop else "."),
            f"{batch['api']} is the documented multi-item form of this operation: {batch['docs']}" if batch and batch.get("api") and batch.get("docs") else None,
            f"The replacement is documented in the service's API reference: {batch['docs']}"
            if batch and batch.get("instead") and batch.get("docs") else None,
            "Batch limits and partial-failure handling are from the service's API reference." if batch and batch.get("limit") else None),
        "when_to_waive": "If the loop runs over a small, fixed number of items (for example a few test fixtures), or "
                         "the operation has no batch form and the cost is acceptable, record a waiver with the reason.",
    }
    evidence = {"call": f"{parsed.get('service', '')} {op}".strip(), "context": where, "loop_line": loop}
    return remediation, evidence, [e for e in expected if e]


def _cs003(parsed: dict, lang: str | None) -> tuple[dict, dict, list[str]]:
    op = parsed.get("op", "the call")
    cloud = "azure" if parsed.get("service", "").lower().startswith("azure") else "aws"
    how = _remediation()["pagination"][cloud].get(lang or "python")
    bare = _bare(op)
    camel = bare[:1].lower() + bare[1:]
    remediation = {
        "action": f"Read every page of {op}.",
        "steps": [how.replace("<op>", camel if lang == "java" else op).replace("<Op>", bare),
                  "If only the first page is wanted on purpose, pass an explicit page size (Limit, MaxKeys, MaxResults, "
                  "...) so the intent is visible; the rule then does not flag it."],
        "batch": None,
        "basis": f"Rule CS-003 matched {parsed.get('service', 'a cloud SDK')} {op}: a paginated operation whose "
                 "continuation token is never read, and no paginator is used.",
        "when_to_waive": "If the result set is bounded and always fits in one page, add a waiver with that reason.",
    }
    expected = ["All results are processed instead of only the first page (a correctness fix).",
                "Request count and read units go up for large result sets: expect higher, not lower, cost."]
    return remediation, {"call": f"{parsed.get('service', '')} {op}".strip(), "context": "no continuation token read"}, expected


def _cs004(parsed: dict, lang: str | None) -> tuple[dict, dict, list[str]]:
    label, where = parsed.get("label", "client"), parsed.get("where", "a handler")
    how = _remediation()["client_reuse"].get(lang or "python")
    remediation = {
        "action": f"Create the {label} once and reuse it, instead of creating a new one inside {where}.",
        "steps": [how],
        "batch": None,
        "basis": f"Rule CS-004 matched a new {label} created inside {where}. SDK clients are designed to be created once and "
                 "shared (connection pooling, cached credentials); see the rule's references.",
        "when_to_waive": "If the client must differ per call (per-tenant credentials or region), cache one client per "
                         "value instead, or record a waiver with that reason.",
    }
    expected = ["Shorter run time per invocation or item (no client set-up and no new connections each time).",
                "The number of API calls stays the same; in serverless functions (AWS Lambda, Azure Functions) billed "
                "duration goes down."]
    return remediation, {"call": label, "context": f"inside {where}"}, expected


# ---------------------------------------------------------------- card

def first_sentence(text: str | None) -> str | None:
    """The first sentence of a catalog text (for the short SOT view)."""
    if not text:
        return None
    m = re.match(r"(.+?[.!?])(\s|$)", text.strip())
    return m.group(1) if m else text.strip()


def _no_batch(remediation: dict) -> bool:
    """CS-001 advice for an operation that has no batch API (known from remediation.yaml)."""
    b = remediation.get("batch")
    return b is not None and not b.get("api") and not b.get("instead")


def _restructure(remediation: dict) -> bool:
    """CS-001 advice to make one call instead of a loop of calls (no batching involved)."""
    return bool((remediation.get("batch") or {}).get("instead"))


def card(finding: dict, source: str | None = None, *, fid: str | None = None) -> dict:
    """The full explanation of one finding (a dict with rule_id, file, line, message, severity)."""
    rule_id, path, line = finding["rule_id"], finding["file"], finding["line"]
    rule = _catalog().get(rule_id, {})
    lang = reliability.language_of(path)
    parsed = parse(rule_id, finding["message"])
    if rule_id == "CS-001":
        remediation, evidence, expected = _cs001(parsed, lang, source, line)
    elif rule_id == "CS-003":
        remediation, evidence, expected = _cs003(parsed, lang)
    elif rule_id == "CS-004":
        remediation, evidence, expected = _cs004(parsed, lang)
    else:
        remediation = {"action": _flat(rule.get("fix_hint")) or "See the rule.", "steps": [], "batch": None,
                       "basis": f"Rule {rule_id}.", "when_to_waive": None}
        evidence, expected = {}, []
    svc_key, svc = service_for(parsed.get("service", "")) if parsed.get("service") else (None, None)
    impact = {k: _flat(v) for k, v in (rule.get("impact") or {}).items()}
    test = reliability.is_test_path(path)
    loop = evidence.get("loop_line")
    call = " ".join(x for x in (evidence.get("call"), evidence.get("context")) if x)
    basis = (f"Static rule {rule_id} ({rule.get('name')}) matched " + (call or finding["message"])
             + f" at line {line}" + (f"; the loop starts at line {loop}" if loop and loop != line else "")
             + ". Detected by code analysis, not by AI.")
    from .accuracy import for_code
    return {
        "id": fid,
        "rule_id": rule_id,
        "rule_name": rule.get("name"),
        "severity": finding["severity"],
        "file": path,
        "line": line,
        "message": finding["message"],
        "language": reliability.LANGUAGE_NAMES.get(lang) if lang else None,
        "kind": "code",
        "finding": {
            "summary": f"{rule_id} {rule.get('name', '')}: {finding['message']} ({path}:{line}).",
            "shows": f"{finding['message']} in {path} at line {line}.",
            "basis": basis,
            "evidence": {**evidence, "snippet": snippet(source, line), "test_code": test,
                         "detection": _flat(rule.get("detection")), "limitations": _flat(rule.get("limitations")),
                         "source": "static rule (no AI): the detector matched this pattern in the code"},
        },
        "rationale": {
            "why": _flat(rule.get("description")),
            "short_why": first_sentence(_flat(rule.get("description"))),
            "impact": impact,
            "impact_short": {k: first_sentence(v) for k, v in impact.items()},
            "source": f"Rule {rule_id} in the CloudCostGuard rule catalog (smells/catalog.yaml)"
                      + (f", with {parsed.get('service')} billing from its pricing page" if svc else "") + ".",
            "source_links": [u for u in ((remediation.get("batch") or {}).get("docs"), svc.get("pricing") if svc else None) if u],
            "service": {"name": parsed.get("service"), "billing": _flat(svc.get("billing")), "pricing": svc.get("pricing")}
            if svc else None,
            "test_code_note": ("This finding is in test code. Test code usually runs against small, throwaway data, "
                               "so the production impact is usually small; check whether it is worth fixing or waiving.")
            if test else None,
        },
        "remediation": {**remediation, "auto": True,
                        "by": "AI Agent (LLM) writes the change; the file is then scanned again"},
        "production_impact": {
            "expected": expected,
            "risks": (rule.get("risks_restructure") if _restructure(remediation) else None)
            or (rule.get("risks_without_batch") if _no_batch(remediation) else None) or rule.get("risks") or [],
            "checks": rule.get("production_checks") or [],
            "disclaimer": DISCLAIMER,
        },
        "reliability": {"detection": reliability.detection(rule_id, path), "fix": reliability.fix_quality(rule_id, path)},
        "accuracy": for_code(rule_id, path),
    }


def scope() -> dict:
    """What the agent supports and what it does not (shown on the website and given to the chatbot)."""
    rules = _catalog()
    return {
        "languages": [
            {"language": "Python", "sdks": "boto3 (client, resource, Session)"},
            {"language": "TypeScript / JavaScript", "sdks": "AWS SDK v3 (@aws-sdk/*), Azure SDK (@azure/*)"},
            {"language": "Java", "sdks": "AWS SDK v2, Azure SDK"},
            {"language": "C#", "sdks": "AWS SDK for .NET, Azure SDK (Cosmos DB, Storage, ...)"},
        ],
        "rules": [{"id": r["id"], "name": r["name"], "status": r["status"], "severity": r.get("severity"),
                   "languages": r.get("languages") or [], "detection": _flat(r.get("detection")),
                   "limitations": _flat(r.get("limitations"))} for r in rules.values()],
        "detection": [
            "Static analysis of source files: the code is parsed, never run, and no cloud account is needed.",
            "A finding means the rule's pattern is present in the code; whether it costs money depends on how often the "
            "code runs and on how much data it handles.",
            "Detection is per function: a cloud call in a helper that is called from a loop is not flagged.",
        ],
        "verification": [
            "Every proposed fix is parsed and the file is scanned again: a fix that introduces a new smell is rejected.",
            "Tests and emulator API counts run only where a test setup exists: the benchmark tasks (always), and your "
            "own repository through the CLI or MCP when .cloudcostguard.yml sets verify.test_command. Code from "
            "GitHub links is never run on the server.",
            "An emulator (LocalStack, moto) is not real AWS: call counts compare before and after, they are not a bill.",
        ],
        "out_of_scope": [
            "Infrastructure as code (Terraform, CloudFormation sizing), instance sizes and storage classes.",
            "Live production monitoring, cost reports and dollar-accurate cost prediction.",
            "Languages and SDKs not listed above (for example Go, Ruby, Google Cloud SDKs).",
            "Rules marked planned (" + ", ".join(r["id"] for r in rules.values() if r["status"] != "active") + ").",
            "Automatic merging or deployment: the agent only proposes changes.",
        ],
        "configuration": {
            "file": ".cloudcostguard.yml",
            "options": ["rules.enabled: which rules run", "waivers: waiver files with documented exceptions",
                        "llm: provider, model and key variable for explanations and fixes",
                        "verify.test_command: optional local test command for fix verification (CLI and MCP)"],
            "waivers": "cloudcostguard-waivers.yml: each entry names a file (glob), a rule, optionally a line, and a "
                       "required reason. Waived findings are listed separately and are never sent for fixing.",
        },
    }
