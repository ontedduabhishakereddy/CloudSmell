"""AST-based detectors for boto3 code: CS-001, CS-003, CS-004.

Two passes over the module:
1. BindingCollector records which names hold boto3 clients, resources and
   sessions (per function scope, plus module/class-wide names such as self.s3).
2. SmellDetector walks the code with a stack of enclosing functions and loops
   and reports smells at each SDK call.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field

from ...catalog import Rule
from ...models import Finding
from . import aws

CLIENT, RESOURCE, SESSION = "client", "resource", "session"

_FUNCTION_NODES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


@dataclass(frozen=True)
class SdkObj:
    kind: str  # client | resource | session
    service: str | None


def dotted_name(node: ast.AST) -> str | None:
    """'self.s3' for Attribute(Name('self'), 's3'); None for anything else."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def _service_arg(call: ast.Call) -> str | None:
    arg = call.args[0] if call.args else None
    for kw in call.keywords:
        if kw.arg == "service_name":
            arg = kw.value
    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
        return arg.value
    return None


def _string_constants(node: ast.AST) -> set[str]:
    return {
        n.value
        for n in ast.walk(node)
        if isinstance(n, ast.Constant) and isinstance(n.value, str)
    }


def _keyword_names(node: ast.AST) -> set[str]:
    return {kw.arg for n in ast.walk(node) if isinstance(n, ast.Call) for kw in n.keywords if kw.arg}


def handles_pagination(node: ast.AST) -> bool:
    """True if the code under node reads or passes a continuation token."""
    return bool((_string_constants(node) | _keyword_names(node)) & aws.TOKEN_KEYS)


class _ScopedVisitor(ast.NodeVisitor):
    """Tracks imports and SDK bindings, and resolves expressions to SdkObj."""

    def __init__(self, tree: ast.Module, imports: dict[str, str], bindings: dict):
        self.tree = tree
        self.imports = imports
        # bindings[None] is the module/class-wide scope; other keys are function nodes.
        self.bindings = bindings
        self.func_stack: list[ast.AST] = []

    # -- resolution -------------------------------------------------------

    def qualified(self, node: ast.AST) -> str | None:
        name = dotted_name(node)
        if name is None:
            return None
        head, _, rest = name.partition(".")
        if head in self.imports:
            head = self.imports[head]
        return f"{head}.{rest}" if rest else head

    def lookup(self, key: str) -> SdkObj | None:
        for scope in reversed(self.func_stack):
            obj = self.bindings.get(scope, {}).get(key)
            if obj:
                return obj
        return self.bindings.get(None, {}).get(key)

    def constructor(self, call: ast.Call) -> SdkObj | None:
        """SdkObj if call creates a boto3 client, resource or session."""
        q = self.qualified(call.func)
        if q in ("boto3.client", "boto3.resource"):
            return SdkObj(q.split(".")[1], _service_arg(call))
        if q in ("boto3.Session", "boto3.session.Session"):
            return SdkObj(SESSION, None)
        if isinstance(call.func, ast.Attribute) and call.func.attr in (CLIENT, RESOURCE):
            recv = self.resolve(call.func.value)
            if recv and recv.kind == SESSION:
                return SdkObj(call.func.attr, _service_arg(call))
        return None

    def resolve(self, expr: ast.AST) -> SdkObj | None:
        if isinstance(expr, (ast.Name, ast.Attribute)):
            key = dotted_name(expr)
            if key:
                return self.lookup(key)
            return None
        if isinstance(expr, ast.Call):
            obj = self.constructor(expr)
            if obj:
                return obj
            func = expr.func
            # Sub-resource constructor, e.g. dynamodb.Table("orders").
            if isinstance(func, ast.Attribute) and func.attr[:1].isupper():
                recv = self.resolve(func.value)
                if recv and recv.kind == RESOURCE:
                    return SdkObj(RESOURCE, recv.service)
        return None

    def collection_item(self, iter_node: ast.AST) -> SdkObj | None:
        """SdkObj for items of bucket.objects.all() and similar collections."""
        if (
            isinstance(iter_node, ast.Call)
            and isinstance(iter_node.func, ast.Attribute)
            and iter_node.func.attr in aws.COLLECTION_METHODS
            and isinstance(iter_node.func.value, ast.Attribute)
        ):
            owner = self.resolve(iter_node.func.value.value)
            if owner and owner.kind == RESOURCE:
                return SdkObj(RESOURCE, owner.service)
        return None

    # -- scope handling ---------------------------------------------------

    def visit_function(self, node: ast.AST) -> None:
        self.func_stack.append(node)
        self.generic_visit(node)
        self.func_stack.pop()

    visit_FunctionDef = visit_AsyncFunctionDef = visit_Lambda = visit_function


class BindingCollector(_ScopedVisitor):
    def bind(self, target: ast.AST, obj: SdkObj) -> None:
        key = dotted_name(target)
        if not key:
            return
        # Attribute bindings (self.s3) are shared across the class's methods.
        scope = self.func_stack[-1] if self.func_stack and "." not in key else None
        self.bindings.setdefault(scope, {})[key] = obj
        if self.func_stack == [] and "." not in key:
            # Class-body attributes are reachable as self.<name>.
            self.bindings.setdefault(None, {}).setdefault(f"self.{key}", obj)

    def visit_Assign(self, node: ast.Assign) -> None:
        obj = self.resolve(node.value)
        if obj:
            for t in node.targets:
                self.bind(t, obj)
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if node.value is not None:
            obj = self.resolve(node.value)
            if obj:
                self.bind(node.target, obj)
        self.generic_visit(node)

    def visit_NamedExpr(self, node: ast.NamedExpr) -> None:
        obj = self.resolve(node.value)
        if obj:
            self.bind(node.target, obj)
        self.generic_visit(node)

    def visit_For(self, node: ast.For) -> None:
        obj = self.collection_item(node.iter)
        if obj:
            self.bind(node.target, obj)
        self.generic_visit(node)

    visit_AsyncFor = visit_For


@dataclass
class _Loop:
    kind: str  # for-loop | while-loop | comprehension
    per_item: bool  # False for pagination loops and loops over paginator pages


@dataclass
class _Frame:
    func: ast.AST | None
    loops: list[_Loop] = field(default_factory=list)


def _is_handler(func: ast.AST | None) -> bool:
    if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return False
    if func.name in aws.HANDLER_NAMES or func.name.endswith("_handler"):
        return True
    params = [a.arg for a in func.args.posonlyargs + func.args.args]
    if params and params[0] in ("self", "cls"):
        params = params[1:]
    return (
        len(params) >= 2
        and params[0] in aws.EVENT_PARAMS
        and params[1] in aws.CONTEXT_PARAMS
    )


def _iterates_pages(iter_node: ast.AST) -> bool:
    """True for paginator.paginate(...) and collection.pages()."""
    return (
        isinstance(iter_node, ast.Call)
        and isinstance(iter_node.func, ast.Attribute)
        and iter_node.func.attr in ("paginate", "pages")
    )


class SmellDetector(_ScopedVisitor):
    def __init__(self, path: str, rules: dict[str, Rule], **kw):
        super().__init__(**kw)
        self.path = path
        self.rules = rules
        self.frames = [_Frame(None)]
        self.findings: set[Finding] = set()
        self._pagination_cache: dict[int, bool] = {}

    def report(self, rule_id: str, node: ast.AST, message: str) -> None:
        rule = self.rules.get(rule_id)
        if rule is None or rule.status != "active":
            return
        self.findings.add(Finding(self.path, node.lineno, rule_id, message, rule.severity or "warning"))

    # -- functions and loops ----------------------------------------------

    def visit_function(self, node: ast.AST) -> None:
        self.frames.append(_Frame(node))
        super().visit_function(node)
        self.frames.pop()

    visit_FunctionDef = visit_AsyncFunctionDef = visit_Lambda = visit_function

    def _loop_body(self, loop: _Loop, nodes: list[ast.AST]) -> None:
        self.frames[-1].loops.append(loop)
        for n in nodes:
            self.visit(n)
        self.frames[-1].loops.pop()

    def visit_For(self, node: ast.For) -> None:
        self.visit(node.iter)  # evaluated once, outside the loop
        per_item = not (_iterates_pages(node.iter) or handles_pagination(node))
        self._loop_body(_Loop("for-loop", per_item), [node.target, *node.body])
        for n in node.orelse:
            self.visit(n)

    visit_AsyncFor = visit_For

    def visit_While(self, node: ast.While) -> None:
        per_item = not handles_pagination(node)
        self._loop_body(_Loop("while-loop", per_item), [node.test, *node.body])
        for n in node.orelse:
            self.visit(n)

    def visit_comprehension_node(self, node: ast.AST) -> None:
        gens = node.generators
        self.visit(gens[0].iter)  # evaluated once, outside the loop
        per_item = not (len(gens) == 1 and _iterates_pages(gens[0].iter))
        inner: list[ast.AST] = [gens[0].target, *gens[0].ifs]
        for g in gens[1:]:
            inner += [g.iter, g.target, *g.ifs]
        inner += [node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt]
        self._loop_body(_Loop("comprehension", per_item), inner)

    visit_ListComp = visit_SetComp = visit_DictComp = visit_GeneratorExp = visit_comprehension_node

    # -- calls ------------------------------------------------------------

    def visit_Call(self, node: ast.Call) -> None:
        self.check_client_creation(node)
        self.check_api_call(node)
        self.generic_visit(node)

    def check_client_creation(self, node: ast.Call) -> None:
        obj = self.constructor(node)
        if not obj or obj.kind == SESSION:
            return
        frame = self.frames[-1]
        label = f"{aws.service_label(obj.service)} {obj.kind}"
        if frame.loops:
            self.report("CS-004", node, f"New {label} created inside {frame.loops[-1].kind}")
        elif _is_handler(frame.func):
            self.report("CS-004", node, f"New {label} created inside Lambda handler '{frame.func.name}'")

    def check_api_call(self, node: ast.Call) -> None:
        func = node.func
        if not isinstance(func, ast.Attribute):
            return
        recv = self.resolve(func.value)
        if recv is None or recv.kind == SESSION:
            return
        op = func.attr
        if op.startswith("_"):
            return
        if recv.kind == CLIENT and op in aws.CLIENT_NON_API:
            return
        if recv.kind == RESOURCE and (op in aws.RESOURCE_NON_API or op[:1].isupper()):
            return

        svc = aws.service_label(recv.service)
        frame = self.frames[-1]

        # CS-001: one call per item.
        if not op.startswith("batch_") and op not in aws.BATCH_OPERATIONS:
            per_item = [loop for loop in frame.loops if loop.per_item]
            if per_item:
                self.report("CS-001", node, f"{svc} {op} called inside {per_item[-1].kind}")

        # CS-003: paginated operation whose continuation token is never used.
        if op in aws.PAGINATED_OPERATIONS:
            kwargs = {kw.arg for kw in node.keywords if kw.arg}
            if kwargs & (aws.TOKEN_KEYS | aws.PAGE_SIZE_KWARGS):
                return
            if not self.scope_handles_pagination(frame.func):
                self.report(
                    "CS-003", node,
                    f"{svc} {op} called without pagination; only the first page of results is read",
                )

    def scope_handles_pagination(self, func: ast.AST | None) -> bool:
        scope = func if func is not None else self.tree
        key = id(scope)
        if key not in self._pagination_cache:
            self._pagination_cache[key] = handles_pagination(scope)
        return self._pagination_cache[key]


def _collect_imports(tree: ast.Module) -> dict[str, str]:
    imports = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.asname:
                    imports[a.asname] = a.name
                else:
                    head = a.name.split(".")[0]
                    imports[head] = head
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            for a in node.names:
                imports[a.asname or a.name] = f"{node.module}.{a.name}"
    return imports


def analyze(source: str, path: str, rules: dict[str, Rule]) -> list[Finding]:
    tree = ast.parse(source, filename=path)
    imports = _collect_imports(tree)
    if not any(v == "boto3" or v.startswith("boto3.") for v in imports.values()):
        return []
    bindings: dict = {}
    # Two passes so bindings derived from later-defined names resolve
    # (e.g. a module-level table used before the resource is assigned).
    for _ in range(2):
        BindingCollector(tree, imports, bindings).visit(tree)
    detector = SmellDetector(path, rules, tree=tree, imports=imports, bindings=bindings)
    detector.visit(tree)
    return sorted(detector.findings)
