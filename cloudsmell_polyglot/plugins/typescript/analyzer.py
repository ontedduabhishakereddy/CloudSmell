"""Tree-sitter based detectors for TypeScript: CS-001, CS-003, CS-004.

Covers the AWS SDK for JavaScript v3 (@aws-sdk/client-*, @aws-sdk/lib-dynamodb)
and common Azure SDK clients (@azure/*). Same design as the Python plugin:

1. BindingCollector records which names hold SDK clients, sub-clients,
   commands and paginators (per function scope, plus module-wide names such
   as this.s3).
2. SmellDetector walks the code with a stack of enclosing functions and loops
   and reports smells at each SDK call. Callbacks of array methods
   (ids.map(id => ...)) count as loops, since they run once per element.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache

import tree_sitter_typescript as tst
from tree_sitter import Language, Node, Parser

from ...catalog import Rule
from ...models import Finding
from ..python import aws
from . import sdk

AWS_CLIENT, AWS_COMMAND, AWS_PAGINATOR = "aws-client", "aws-command", "aws-paginator"
AZ_CLIENT, AZ_SUB, AZ_LAZY = "azure-client", "azure-sub-client", "azure-lazy"
AZURE_KINDS = (AZ_CLIENT, AZ_SUB, AZ_LAZY)

FUNCTION_TYPES = (
    "function_declaration", "function_expression", "arrow_function", "method_definition",
    "generator_function_declaration", "generator_function",
)
_WRAPPERS = (
    "await_expression", "parenthesized_expression", "as_expression", "non_null_expression",
    "satisfies_expression", "type_assertion",
)
_NAME_TYPES = (
    "identifier", "property_identifier", "shorthand_property_identifier",
    "shorthand_property_identifier_pattern", "string_fragment",
)


@dataclass(frozen=True)
class SdkObj:
    kind: str
    service: str | None  # boto3 service name for AWS, display label for Azure
    op: str | None = None  # operation of an AWS command (GetItem)


@dataclass(frozen=True)
class Imported:
    package: str
    name: str | None  # imported symbol; None for a namespace or whole-module import


@lru_cache(maxsize=None)
def _parser(tsx: bool) -> Parser:
    return Parser(Language(tst.language_tsx() if tsx else tst.language_typescript()))


def _text(node: Node | None) -> str:
    return node.text.decode("utf-8") if node is not None else ""


def _unwrap(node: Node | None) -> Node | None:
    while node is not None and node.type in _WRAPPERS and node.named_children:
        node = node.named_children[0]
    return node


def _string_value(node: Node | None) -> str | None:
    if node is not None and node.type in ("string", "template_string"):
        if any(c.type == "template_substitution" for c in node.named_children):
            return None
        return "".join(_text(c) for c in node.named_children if c.type == "string_fragment")
    return None


def dotted_name(node: Node | None) -> str | None:
    """'this.s3' for this.s3, 's3' for s3, None for anything else."""
    node = _unwrap(node)
    if node is None:
        return None
    if node.type in ("identifier", "this"):
        return _text(node)
    if node.type == "member_expression":
        prop = node.child_by_field_name("property")
        if prop is not None and prop.type in ("property_identifier", "private_property_identifier"):
            base = dotted_name(node.child_by_field_name("object"))
            return f"{base}.{_text(prop)}" if base else None
    return None


def _first_arg(call: Node) -> Node | None:
    args = call.child_by_field_name("arguments")
    return args.named_children[0] if args is not None and args.named_children else None


def _object_keys(node: Node | None) -> set[str]:
    node = _unwrap(node)
    if node is None or node.type != "object":
        return set()
    keys = set()
    for c in node.named_children:
        if c.type == "pair":
            key = c.child_by_field_name("key")
            keys.add(_string_value(key) or _text(key))
        elif c.type == "shorthand_property_identifier":
            keys.add(_text(c))
    return keys


def _names(node: Node) -> set[str]:
    """Identifiers, property names and string contents under node."""
    out, stack = set(), [node]
    while stack:
        n = stack.pop()
        if n.type in _NAME_TYPES:
            out.add(_text(n))
        stack.extend(n.children)
    return out


def _walk(node: Node):
    stack = [node]
    while stack:
        n = stack.pop()
        yield n
        stack.extend(reversed(n.children))


def collect_imports(root: Node) -> dict[str, Imported]:
    """Local name -> Imported, for @aws-sdk/* and @azure/* imports and requires."""
    imports: dict[str, Imported] = {}

    def relevant(pkg: str | None) -> bool:
        return bool(pkg) and (sdk.is_aws_package(pkg) or pkg in sdk.AZURE_SERVICES)

    for n in _walk(root):
        if n.type == "import_statement":
            pkg = _string_value(n.child_by_field_name("source"))
            if not relevant(pkg):
                continue
            for clause in (c for c in n.named_children if c.type == "import_clause"):
                for c in clause.named_children:
                    if c.type == "identifier":
                        imports[_text(c)] = Imported(pkg, None)
                    elif c.type == "namespace_import":
                        for ident in c.named_children:
                            imports[_text(ident)] = Imported(pkg, None)
                    elif c.type == "named_imports":
                        for spec in (s for s in c.named_children if s.type == "import_specifier"):
                            name = _text(spec.child_by_field_name("name"))
                            alias = spec.child_by_field_name("alias")
                            imports[_text(alias) if alias is not None else name] = Imported(pkg, name)
        elif n.type == "variable_declarator":
            value = _unwrap(n.child_by_field_name("value"))
            if value is None or value.type != "call_expression" or _text(value.child_by_field_name("function")) != "require":
                continue
            pkg = _string_value(_first_arg(value))
            if not relevant(pkg):
                continue
            target = n.child_by_field_name("name")
            if target.type == "identifier":
                imports[_text(target)] = Imported(pkg, None)
            elif target.type == "object_pattern":
                for c in target.named_children:
                    if c.type == "shorthand_property_identifier_pattern":
                        imports[_text(c)] = Imported(pkg, _text(c))
                    elif c.type == "pair_pattern":
                        imports[_text(c.child_by_field_name("value"))] = Imported(pkg, _text(c.child_by_field_name("key")))
    return imports


class _Scoped:
    """Tracks SDK bindings per function scope and resolves expressions to SdkObj."""

    def __init__(self, root: Node, imports: dict[str, Imported], bindings: dict):
        self.root = root
        self.imports = imports
        self.bindings = bindings  # bindings[None] is module-wide; other keys are function node ids
        self.func_stack: list[Node] = []

    # -- traversal --------------------------------------------------------

    def visit(self, node: Node) -> None:
        handler = getattr(self, "visit_" + node.type, None)
        if handler is not None:
            handler(node)
        elif node.type in FUNCTION_TYPES:
            self.visit_function(node)
        else:
            self.generic_visit(node)

    def generic_visit(self, node: Node) -> None:
        for c in node.named_children:
            self.visit(c)

    def visit_function(self, node: Node) -> None:
        self.func_stack.append(node)
        self.generic_visit(node)
        self.func_stack.pop()

    # -- resolution -------------------------------------------------------

    def imported(self, node: Node | None) -> Imported | None:
        node = _unwrap(node)
        if node is None:
            return None
        if node.type == "identifier":
            return self.imports.get(_text(node))
        if node.type == "member_expression":
            obj = node.child_by_field_name("object")
            ns = self.imports.get(_text(obj)) if obj is not None and obj.type == "identifier" else None
            if ns is not None and ns.name is None:
                return Imported(ns.package, _text(node.child_by_field_name("property")))
        return None

    def lookup(self, key: str) -> SdkObj | None:
        for scope in reversed(self.func_stack):
            obj = self.bindings.get(scope.id, {}).get(key)
            if obj:
                return obj
        return self.bindings.get(None, {}).get(key)

    def creation(self, node: Node) -> SdkObj | None:
        """SdkObj if node creates a new SDK client (new connection / HTTP pipeline)."""
        node = _unwrap(node)
        if node is None:
            return None
        if node.type == "new_expression":
            imp = self.imported(node.child_by_field_name("constructor"))
            if imp is None or not imp.name:
                return None
            if sdk.is_aws_package(imp.package) and imp.name[:1].isupper() and not imp.name.endswith("Command"):
                return SdkObj(AWS_CLIENT, sdk.aws_service(imp.package))
            if imp.package in sdk.AZURE_SERVICES and imp.name.endswith("Client"):
                return SdkObj(AZ_CLIENT, sdk.AZURE_SERVICES[imp.package])
        elif node.type == "call_expression":
            fn = node.child_by_field_name("function")
            if fn is not None and fn.type == "member_expression":
                imp = self.imported(fn.child_by_field_name("object"))
                prop = _text(fn.child_by_field_name("property"))
                if imp and imp.package in sdk.AZURE_SERVICES and prop in sdk.AZURE_STATIC_CONSTRUCTORS:
                    return SdkObj(AZ_CLIENT, sdk.AZURE_SERVICES[imp.package])
        return None

    def resolve(self, expr: Node | None) -> SdkObj | None:
        expr = _unwrap(expr)
        if expr is None:
            return None
        if expr.type in ("identifier", "this", "member_expression"):
            key = dotted_name(expr)
            obj = self.lookup(key) if key else None
            if obj:
                return obj
            if expr.type == "member_expression":
                recv = self.resolve(expr.child_by_field_name("object"))
                prop = _text(expr.child_by_field_name("property"))
                if recv and recv.kind in (AZ_CLIENT, AZ_SUB) and prop in sdk.AZURE_SUB_CLIENT_PROPERTIES:
                    return SdkObj(AZ_SUB, recv.service)
            return None
        created = self.creation(expr)
        if created:
            return created
        if expr.type == "new_expression":
            imp = self.imported(expr.child_by_field_name("constructor"))
            if imp and imp.name and sdk.is_aws_package(imp.package) and imp.name.endswith("Command"):
                return SdkObj(AWS_COMMAND, sdk.aws_service(imp.package), imp.name[: -len("Command")])
            return None
        if expr.type != "call_expression":
            return None
        fn = expr.child_by_field_name("function")
        imp = self.imported(fn)
        if imp and imp.name and sdk.is_aws_package(imp.package) and imp.name.startswith("paginate"):
            return SdkObj(AWS_PAGINATOR, sdk.aws_service(imp.package))
        if fn is None or fn.type != "member_expression":
            return None
        method = _text(fn.child_by_field_name("property"))
        owner = fn.child_by_field_name("object")
        # DynamoDBDocumentClient.from(client) wraps an existing client.
        imp = self.imported(owner)
        if imp and imp.package == sdk.AWS_LIB_DYNAMODB and method == "from":
            return SdkObj(AWS_CLIENT, "dynamodb")
        recv = self.resolve(owner)
        if recv and recv.kind in (AZ_CLIENT, AZ_SUB):
            if method in sdk.AZURE_SUB_CLIENT_METHODS or sdk.AZURE_SUB_CLIENT_PATTERN.match(method):
                return SdkObj(AZ_SUB, recv.service)
            if method in sdk.AZURE_LAZY_METHODS:
                return SdkObj(AZ_LAZY, recv.service)
        # container.listBlobsFlat().byPage(): pages of an Azure list result.
        if method == "byPage":
            service = self.azure_call_service(owner)
            if service:
                return SdkObj(AZ_LAZY, service)
        return None

    def azure_call_service(self, node: Node | None) -> str | None:
        """Service label if node is a method call on an Azure client."""
        node = _unwrap(node)
        if node is None or node.type != "call_expression":
            return None
        fn = node.child_by_field_name("function")
        if fn is None or fn.type != "member_expression":
            return None
        recv = self.resolve(fn.child_by_field_name("object"))
        return recv.service if recv and recv.kind in AZURE_KINDS else None


class BindingCollector(_Scoped):
    def bind(self, key: str | None, obj: SdkObj) -> None:
        if not key:
            return
        scope = self.func_stack[-1].id if self.func_stack and not key.startswith("this.") else None
        self.bindings.setdefault(scope, {})[key] = obj

    def visit_variable_declarator(self, node: Node) -> None:
        target = node.child_by_field_name("name")
        obj = self.resolve(node.child_by_field_name("value"))
        if obj and target is not None and target.type == "identifier":
            self.bind(_text(target), obj)
        self.generic_visit(node)

    def visit_assignment_expression(self, node: Node) -> None:
        obj = self.resolve(node.child_by_field_name("right"))
        if obj:
            self.bind(dotted_name(node.child_by_field_name("left")), obj)
        self.generic_visit(node)

    def visit_public_field_definition(self, node: Node) -> None:
        # Class fields: private readonly s3 = new S3Client({})
        obj = self.resolve(node.child_by_field_name("value"))
        name = node.child_by_field_name("name")
        if obj and name is not None:
            self.bindings.setdefault(None, {})[f"this.{_text(name)}"] = obj
        self.generic_visit(node)


@dataclass
class _Loop:
    kind: str
    per_item: bool  # False for pagination loops and loops over pages


@dataclass
class _Frame:
    func: Node | None
    loops: list[_Loop] = field(default_factory=list)


def _function_name(func: Node) -> str | None:
    name = func.child_by_field_name("name")
    if name is not None:
        return _text(name)
    parent = func.parent
    if parent is None:
        return None
    if parent.type == "variable_declarator":
        return _text(parent.child_by_field_name("name"))
    if parent.type == "assignment_expression":
        left = dotted_name(parent.child_by_field_name("left"))
        return left.rsplit(".", 1)[-1] if left else None
    if parent.type == "pair":
        key = parent.child_by_field_name("key")
        return _string_value(key) or _text(key)
    if parent.type == "public_field_definition":
        return _text(parent.child_by_field_name("name"))
    return None


def _param_names(func: Node) -> list[str]:
    single = func.child_by_field_name("parameter")  # x => ...
    if single is not None:
        return [_text(single)]
    params = func.child_by_field_name("parameters")
    names = []
    for p in params.named_children if params is not None else []:
        pattern = p.child_by_field_name("pattern")
        names.append(_text(pattern) if pattern is not None else _text(p))
    return names


def _handler_name(func: Node | None) -> str | None:
    """The function's name if it looks like a Lambda / Azure Functions handler."""
    if func is None or func.type not in FUNCTION_TYPES:
        return None
    name = _function_name(func)
    params = _param_names(func)
    if name and (name in sdk.HANDLER_NAMES or name.endswith("Handler") or name.endswith("_handler")):
        return name
    if len(params) >= 2 and params[1] in sdk.CONTEXT_PARAMS and params[0] in (sdk.EVENT_PARAMS | sdk.REQUEST_PARAMS):
        return name or "handler"
    return None


def _array_callback(func: Node) -> str | None:
    """'.map() callback' if func is passed to an array method such as map/forEach."""
    args = func.parent
    call = args.parent if args is not None and args.type == "arguments" else None
    if call is None or call.type != "call_expression":
        return None
    fn = call.child_by_field_name("function")
    if fn is not None and fn.type == "member_expression":
        method = _text(fn.child_by_field_name("property"))
        if method in sdk.ARRAY_CALLBACK_METHODS:
            return f".{method}() callback"
    return None


class SmellDetector(_Scoped):
    def __init__(self, path: str, rules: dict[str, Rule], **kw):
        super().__init__(**kw)
        self.path = path
        self.rules = rules
        self.frames = [_Frame(None)]
        self.findings: set[Finding] = set()
        self._pagination_cache: dict[int, bool] = {}

    def report(self, rule_id: str, node: Node, message: str) -> None:
        rule = self.rules.get(rule_id)
        if rule is None or rule.status != "active":
            return
        self.findings.add(Finding(self.path, node.start_point[0] + 1, rule_id, message, rule.severity or "warning"))

    # -- functions and loops ----------------------------------------------

    def visit_function(self, node: Node) -> None:
        callback = _array_callback(node)
        self.frames.append(_Frame(node, [_Loop(callback, True)] if callback else []))
        super().visit_function(node)
        self.frames.pop()

    def _loop_body(self, loop: _Loop, nodes: list[Node | None]) -> None:
        self.frames[-1].loops.append(loop)
        for n in nodes:
            if n is not None:
                self.visit(n)
        self.frames[-1].loops.pop()

    def visit_for_statement(self, node: Node) -> None:
        init = node.child_by_field_name("initializer")
        if init is not None:
            self.visit(init)  # evaluated once, outside the loop
        per_item = not self.handles_pagination(node)
        self._loop_body(_Loop("for-loop", per_item), [
            node.child_by_field_name("condition"), node.child_by_field_name("increment"),
            node.child_by_field_name("body"),
        ])

    def visit_for_in_statement(self, node: Node) -> None:
        tokens = {c.type for c in node.children}
        kind = "for await...of loop" if "await" in tokens else "for...of loop" if "of" in tokens else "for...in loop"
        right = node.child_by_field_name("right")
        if right is not None:
            self.visit(right)  # evaluated once, outside the loop
        per_item = not (self.iterates_pages(right) or self.handles_pagination(node))
        self._loop_body(_Loop(kind, per_item), [node.child_by_field_name("left"), node.child_by_field_name("body")])

    def visit_while_statement(self, node: Node) -> None:
        self._loop_body(_Loop("while-loop", not self.handles_pagination(node)), list(node.named_children))

    def visit_do_statement(self, node: Node) -> None:
        self._loop_body(_Loop("do...while loop", not self.handles_pagination(node)), list(node.named_children))

    def iterates_pages(self, expr: Node | None) -> bool:
        """True for paginateX(...) iterators and Azure .byPage()."""
        obj = self.resolve(expr)
        if obj and obj.kind == AWS_PAGINATOR:
            return True
        expr = _unwrap(expr)
        if expr is not None and expr.type == "call_expression":
            fn = expr.child_by_field_name("function")
            return fn is not None and fn.type == "member_expression" and _text(fn.child_by_field_name("property")) == "byPage"
        return False

    def handles_pagination(self, node: Node) -> bool:
        """True if code under node follows a continuation token or uses a paginator."""
        names = _names(node)
        if names & sdk.TOKEN_KEYS:
            return True
        return any(
            (imp := self.imports.get(n)) is not None and imp.name and imp.name.startswith("paginate")
            for n in names
        )

    def scope_handles_pagination(self, func: Node | None) -> bool:
        scope = func if func is not None else self.root
        if scope.id not in self._pagination_cache:
            self._pagination_cache[scope.id] = self.handles_pagination(scope)
        return self._pagination_cache[scope.id]

    def _per_item_loop(self) -> _Loop | None:
        loops = [loop for loop in self.frames[-1].loops if loop.per_item]
        return loops[-1] if loops else None

    # -- calls ------------------------------------------------------------

    def visit_new_expression(self, node: Node) -> None:
        self.check_client_creation(node)
        self.generic_visit(node)

    def visit_call_expression(self, node: Node) -> None:
        self.check_client_creation(node)
        self.check_api_call(node)
        self.generic_visit(node)

    def check_client_creation(self, node: Node) -> None:
        obj = self.creation(node)
        if obj is None:
            return
        frame = self.frames[-1]
        if obj.kind == AWS_CLIENT:
            label, handler_kind = f"{aws.service_label(obj.service)} client", "Lambda handler"
        else:
            label, handler_kind = f"{obj.service} client", "function handler"
        if frame.loops:
            self.report("CS-004", node, f"New {label} created inside {frame.loops[-1].kind}")
            return
        name = _handler_name(frame.func)
        if name:
            self.report("CS-004", node, f"New {label} created inside {handler_kind} '{name}'")

    def check_api_call(self, node: Node) -> None:
        fn = node.child_by_field_name("function")
        if fn is None or fn.type != "member_expression":
            return
        recv = self.resolve(fn.child_by_field_name("object"))
        if recv is None:
            return
        method = _text(fn.child_by_field_name("property"))
        if recv.kind == AWS_CLIENT:
            self.check_aws_call(node, recv, method)
        elif recv.kind in AZURE_KINDS:
            self.check_azure_call(node, recv, method)

    def check_aws_call(self, node: Node, client: SdkObj, method: str) -> None:
        if method == "send":
            arg = _first_arg(node)
            cmd = self.resolve(arg)
            op = cmd.op if cmd and cmd.kind == AWS_COMMAND else None
            display = f"{op}Command" if op else "send"
            arg = _unwrap(arg)
            command_input = _first_arg(arg) if arg is not None and arg.type == "new_expression" else None
        elif method in sdk.AWS_CLIENT_NON_API or method.startswith("_"):
            return
        else:  # aggregated client: s3.getObject({...})
            op = display = method
            command_input = _first_arg(node)
        svc = aws.service_label(client.service)

        # CS-001: one call per item.
        loop = self._per_item_loop()
        if loop and not (op and sdk.aws_is_batch(op)):
            self.report("CS-001", node, f"{svc} {display} called inside {loop.kind}")

        # CS-003: paginated operation whose continuation token is never used.
        if op and sdk.aws_is_paginated(op):
            if _object_keys(command_input) & (sdk.TOKEN_KEYS | sdk.PAGE_SIZE_KEYS):
                return
            if not self.scope_handles_pagination(self.frames[-1].func):
                self.report("CS-003", node, f"{svc} {display} called without pagination; only the first page of results is read")

    def check_azure_call(self, node: Node, recv: SdkObj, method: str) -> None:
        if recv.kind == AZ_LAZY:
            if method not in ("fetchAll", "fetchNext", "next"):
                return
        elif (
            method in sdk.AZURE_NON_API
            or method in sdk.AZURE_SUB_CLIENT_METHODS
            or sdk.AZURE_SUB_CLIENT_PATTERN.match(method)
            or method in sdk.AZURE_LAZY_METHODS
            or method in sdk.AZURE_STATIC_CONSTRUCTORS
        ):
            return

        # CS-001: one call per item.
        loop = self._per_item_loop()
        if loop and method not in sdk.AZURE_BATCH_METHODS:
            self.report("CS-001", node, f"{recv.service} {method} called inside {loop.kind}")

        # CS-003: only the first page of a query or listing is read.
        if recv.kind == AZ_LAZY and method in ("fetchNext", "next"):
            scope = self.frames[-1].func or self.root
            if _names(scope) & sdk.AZURE_PAGE_SIZE_KEYS:
                return  # an explicit page size: reading one page is intentional
            if not self.scope_handles_pagination(self.frames[-1].func):
                self.report("CS-003", node, f"{recv.service} {method} called without pagination; only the first page of results is read")


def has_syntax_errors(source: str, path: str) -> bool:
    """True if tree-sitter finds syntax errors in a TypeScript file."""
    return _parser(path.endswith(".tsx")).parse(source.encode("utf-8")).root_node.has_error


def syntax_errors(source: str, path: str, limit: int = 3) -> list[tuple[int, str]]:
    """(1-based line, description) of the first syntax errors tree-sitter finds."""
    root = _parser(path.endswith(".tsx")).parse(source.encode("utf-8")).root_node
    lines = source.splitlines()
    out: list[tuple[int, str]] = []
    stack = [root]
    while stack and len(out) < limit:
        n = stack.pop()
        if n.is_missing or n.type == "ERROR":
            row = n.start_point[0]
            what = f"missing '{n.type}'" if n.is_missing else "unexpected code"
            text = lines[row].strip() if row < len(lines) else ""
            out.append((row + 1, f"{what}: {text[:160]}"))
            continue
        if n.has_error:
            stack.extend(reversed(n.children))
    return out


def analyze(source: str, path: str, rules: dict[str, Rule]) -> list[Finding]:
    tree = _parser(path.endswith(".tsx")).parse(source.encode("utf-8"))
    root = tree.root_node
    imports = collect_imports(root)
    if not imports:
        return []
    bindings: dict = {}
    # Two passes so bindings derived from later-defined names resolve.
    for _ in range(2):
        BindingCollector(root, imports, bindings).visit(root)
    detector = SmellDetector(path, rules, root=root, imports=imports, bindings=bindings)
    detector.visit(root)
    return sorted(detector.findings)
