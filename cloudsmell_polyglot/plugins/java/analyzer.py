"""Tree-sitter based detectors for Java: CS-001, CS-003, CS-004.

AWS SDK for Java v2 (software.amazon.awssdk.*) and the common Azure SDK clients
(com.azure.*). Same design as the Python and TypeScript plugins: first record
which variables, fields and parameters hold SDK clients (by value, or by their
declared type, so injected clients are found too), then walk the code with a
stack of methods and loops and report smells at each SDK call. Lambdas passed
to stream methods (ids.forEach(id -> ...), .map(...)) count as loops.
"""

from __future__ import annotations

import re
from functools import lru_cache

import tree_sitter_java as tsjava
from tree_sitter import Language, Node, Parser

from ...catalog import Rule
from ...models import Finding
from ..python import aws
from ..typescript import sdk as ts_sdk
from .._treesitter import (
    AWS_CLIENT, AWS_PAGINATOR, AZ_CLIENT, AZ_LAZY, AZ_SUB, AZURE_KINDS, CS_PAGE_SIZE_KEYS, CS_TOKEN_KEYS,
    SUB_CLIENT_GETTER, Frame, Loop, SdkObj, azure_label, names_lower, syntax_errors as _syntax_errors, text, walk,
)

AWS_PREFIX = "software.amazon.awssdk."
AZURE_PREFIX = "com.azure."

# awssdk.services.<package> -> boto3 service name, where they differ.
AWS_PACKAGES = {"cloudwatchlogs": "logs", "sfn": "stepfunctions", "eventbridge": "events"}
AZURE_PACKAGES = {
    "com.azure.storage.blob": "Azure Blob Storage",
    "com.azure.storage.queue": "Azure Queue Storage",
    "com.azure.data.tables": "Azure Table Storage",
    "com.azure.cosmos": "Azure Cosmos DB",
    "com.azure.messaging.servicebus": "Azure Service Bus",
    "com.azure.messaging.eventhubs": "Azure Event Hubs",
    "com.azure.security.keyvault.secrets": "Azure Key Vault",
}
AZURE_CLASS_PREFIXES = {
    "Blob": "Azure Blob Storage", "Queue": "Azure Queue Storage", "Table": "Azure Table Storage",
    "Cosmos": "Azure Cosmos DB", "ServiceBus": "Azure Service Bus", "EventHub": "Azure Event Hubs",
    "Secret": "Azure Key Vault",
}

AWS_NON_API = {"close", "serviceName", "serviceClientConfiguration", "waiter", "utilities"}
AZURE_SUB_METHODS = {"getDatabase", "getContainer", "createSender", "createReceiver"}
AZURE_LAZY_METHODS = {"queryItems", "readAllItems", "listBlobs", "listBlobContainers", "listEntities", "iterableByPage"}
# Azure getters that do call the service (all other get* methods are local).
AZURE_NETWORK_GETTERS = {"getProperties", "getAccountInfo", "getAccessPolicy", "getTags", "getStatistics", "getSecret"}
AZURE_BATCH_METHODS = {"executeBulkOperations", "executeCosmosBatch", "readMany", "sendMessages", "send",
                       "submitTransaction", "deleteBlobs", "setBlobsAccessTier", "submitBatch"}
STREAM_METHODS = {"forEach", "forEachOrdered", "map", "flatMap", "filter", "peek", "anyMatch", "allMatch",
                  "noneMatch", "reduce", "mapToObj", "mapToInt", "mapToLong"}
HANDLER_NAMES = {"handleRequest", "handle", "handler"}
HANDLER_PARAM_TYPES = {"Context", "ExecutionContext"}  # AWS Lambda, Azure Functions
_NAME_TYPES = ("identifier", "type_identifier")
_FUNCTIONS = ("method_declaration", "constructor_declaration", "lambda_expression")


@lru_cache(maxsize=None)
def _parser() -> Parser:
    return Parser(Language(tsjava.language()))


def syntax_errors(source: str, path: str = "") -> list[tuple[int, str]]:
    return _syntax_errors(_parser().parse(source.encode("utf-8")).root_node, source)


def _unwrap(n: Node | None) -> Node | None:
    while n is not None and n.type in ("parenthesized_expression", "cast_expression") and n.named_children:
        n = n.child_by_field_name("value") or n.named_children[-1]
    return n


def _type_name(n: Node | None) -> str:
    """'DynamoDbClient' for DynamoDbClient, List<X> -> 'List', a.b.C -> 'C'."""
    if n is None:
        return ""
    if n.type == "generic_type":
        return _type_name(n.named_children[0])
    return text(n).rsplit(".", 1)[-1]


def _chain_root(n: Node) -> Node:
    """Innermost receiver of a call chain: S3Client.builder().region(r).build() -> S3Client."""
    while n.type == "method_invocation" and n.child_by_field_name("object") is not None:
        n = _unwrap(n.child_by_field_name("object"))
    return n


class _Imports:
    def __init__(self, root: Node):
        self.classes: dict[str, str] = {}  # simple name -> package
        self.wildcards: list[str] = []
        for n in root.named_children:
            if n.type != "import_declaration":
                continue
            name = next((text(c) for c in n.named_children if c.type in ("scoped_identifier", "identifier")), "")
            if any(c.type == "asterisk" for c in n.named_children):
                self.wildcards.append(name)
            elif "." in name:
                pkg, _, cls = name.rpartition(".")
                self.classes[cls] = pkg
        self.aws = any(p.startswith(AWS_PREFIX) for p in [*self.classes.values(), *self.wildcards])
        self.azure = any(p.startswith(AZURE_PREFIX) for p in [*self.classes.values(), *self.wildcards])

    def package(self, cls: str, prefix: str) -> str | None:
        pkg = self.classes.get(cls)
        if pkg and pkg.startswith(prefix):
            return pkg
        return next((w for w in self.wildcards if w.startswith(prefix)), None)

    def aws_client(self, cls: str) -> str | None:
        """boto3 service name if cls is an AWS SDK v2 service client class."""
        if not cls.endswith("Client") or "Enhanced" in cls or "Presigner" in cls:
            return None
        pkg = self.package(cls, AWS_PREFIX + "services.")
        if pkg is None:
            return None
        svc = pkg[len(AWS_PREFIX + "services."):].split(".")[0]
        return AWS_PACKAGES.get(svc, svc)

    def azure_service(self, cls: str) -> str | None:
        """Display label if cls is an Azure SDK class from a supported package.
        An explicit import names the package; with wildcard imports the class
        name decides (CosmosContainer -> Cosmos DB), since several com.azure.*
        packages may be imported."""
        explicit = self.classes.get(cls)
        if explicit is not None:
            if not explicit.startswith(AZURE_PREFIX):
                return None
            return next((label for prefix, label in AZURE_PACKAGES.items() if explicit.startswith(prefix)),
                        azure_label(cls, AZURE_CLASS_PREFIXES))
        if not any(w.startswith(AZURE_PREFIX) for w in self.wildcards):
            return None
        by_name = azure_label(cls, AZURE_CLASS_PREFIXES)
        if by_name:
            return by_name
        pkg = next(w for w in self.wildcards if w.startswith(AZURE_PREFIX))
        return next((label for prefix, label in AZURE_PACKAGES.items() if pkg.startswith(prefix)), None)


class _Base:
    def __init__(self, root: Node, imports: _Imports, bindings: dict):
        self.root, self.imports, self.bindings = root, imports, bindings
        self.func_stack: list[Node] = []

    def visit(self, n: Node) -> None:
        handler = getattr(self, "visit_" + n.type, None)
        if handler is not None:
            handler(n)
        elif n.type in _FUNCTIONS:
            self.visit_function(n)
        else:
            self.generic_visit(n)

    def generic_visit(self, n: Node) -> None:
        for c in n.named_children:
            self.visit(c)

    def visit_function(self, n: Node) -> None:
        self.func_stack.append(n)
        self.generic_visit(n)
        self.func_stack.pop()

    # -- resolution ---------------------------------------------------------

    def lookup(self, name: str) -> SdkObj | None:
        for scope in reversed(self.func_stack):
            obj = self.bindings.get(scope.id, {}).get(name)
            if obj:
                return obj
        return self.bindings.get(None, {}).get(name)

    def by_type(self, type_node: Node | None) -> SdkObj | None:
        cls = _type_name(type_node)
        if self.imports.aws and (svc := self.imports.aws_client(cls)):
            return SdkObj(AWS_CLIENT, svc)
        if self.imports.azure and cls.endswith(("Client", "AsyncClient")) and (label := self.imports.azure_service(cls)):
            return SdkObj(AZ_SUB if "Service" not in cls and not cls.startswith("Cosmos") else AZ_CLIENT, label)
        if self.imports.azure and cls in ("CosmosContainer", "CosmosDatabase", "CosmosAsyncContainer") and (label := self.imports.azure_service(cls)):
            return SdkObj(AZ_SUB, label)
        return None

    def creation(self, n: Node) -> SdkObj | None:
        """SdkObj if n builds a new client: S3Client.create(), XClient.builder()...build(),
        new BlobServiceClientBuilder()...buildClient()."""
        n = _unwrap(n)
        if n is None or n.type != "method_invocation":
            return None
        method = text(n.child_by_field_name("name"))
        root = _chain_root(n)
        if method in ("create", "build") and root.type == "identifier" and self.imports.aws:
            svc = self.imports.aws_client(text(root))
            if svc:
                return SdkObj(AWS_CLIENT, svc)
        if method in ("buildClient", "buildAsyncClient") and root.type == "object_creation_expression" and self.imports.azure:
            builder = _type_name(root.child_by_field_name("type"))
            if builder.endswith("ClientBuilder") and (label := self.imports.azure_service(builder)):
                return SdkObj(AZ_CLIENT, label)
        return None

    def resolve(self, n: Node | None) -> SdkObj | None:
        n = _unwrap(n)
        if n is None:
            return None
        if n.type == "identifier":
            return self.lookup(text(n))
        if n.type == "field_access":
            return self.lookup(text(n.child_by_field_name("field")))
        if n.type != "method_invocation":
            return None
        created = self.creation(n)
        if created:
            return created
        method = text(n.child_by_field_name("name"))
        recv = self.resolve(n.child_by_field_name("object"))
        if recv is None:
            return None
        if recv.kind == AWS_CLIENT and method.endswith("Paginator"):
            return SdkObj(AWS_PAGINATOR, recv.service)
        if recv.kind in (AZ_CLIENT, AZ_SUB):
            if method in AZURE_SUB_METHODS or SUB_CLIENT_GETTER.match(method):
                return SdkObj(AZ_SUB, recv.service)
            if method in AZURE_LAZY_METHODS:
                return SdkObj(AZ_LAZY, recv.service)
        return None


class BindingCollector(_Base):
    def bind(self, name: str, obj: SdkObj, module_wide: bool = False) -> None:
        scope = None if module_wide or not self.func_stack else self.func_stack[-1].id
        self.bindings.setdefault(scope, {})[name] = obj

    def _declarators(self, n: Node, module_wide: bool) -> None:
        type_obj = self.by_type(n.child_by_field_name("type"))
        for d in (c for c in n.named_children if c.type == "variable_declarator"):
            obj = self.resolve(d.child_by_field_name("value")) or type_obj
            if obj:
                self.bind(text(d.child_by_field_name("name")), obj, module_wide)

    def visit_local_variable_declaration(self, n: Node) -> None:
        self._declarators(n, module_wide=False)
        self.generic_visit(n)

    def visit_field_declaration(self, n: Node) -> None:
        self._declarators(n, module_wide=True)
        self.generic_visit(n)

    def visit_formal_parameter(self, n: Node) -> None:
        obj = self.by_type(n.child_by_field_name("type"))
        if obj:
            self.bind(text(n.child_by_field_name("name")), obj)

    def visit_assignment_expression(self, n: Node) -> None:
        obj = self.resolve(n.child_by_field_name("right"))
        left = n.child_by_field_name("left")
        if obj and left is not None:
            if left.type == "field_access":
                self.bind(text(left.child_by_field_name("field")), obj, module_wide=True)
            elif left.type == "identifier":
                self.bind(text(left), obj)
        self.generic_visit(n)


def _stream_callback(fn: Node) -> str | None:
    args = fn.parent
    call = args.parent if args is not None and args.type == "argument_list" else None
    if call is not None and call.type == "method_invocation":
        name = text(call.child_by_field_name("name"))
        if name in STREAM_METHODS:
            return f".{name}() callback"
    return None


def _handler_name(fn: Node | None) -> str | None:
    if fn is None or fn.type != "method_declaration":
        return None
    name = text(fn.child_by_field_name("name"))
    if name in HANDLER_NAMES or name.endswith("Handler"):
        return name
    params = fn.child_by_field_name("parameters")
    for p in params.named_children if params is not None else []:
        if _type_name(p.child_by_field_name("type")) in HANDLER_PARAM_TYPES:
            return name
    modifiers = next((c for c in fn.named_children if c.type == "modifiers"), None)
    if modifiers is not None and any(
        c.type in ("annotation", "marker_annotation") and text(c.child_by_field_name("name")) == "FunctionName"
        for c in modifiers.named_children
    ):
        return name
    return None


class SmellDetector(_Base):
    def __init__(self, path: str, rules: dict[str, Rule], **kw):
        super().__init__(**kw)
        self.path, self.rules = path, rules
        self.frames = [Frame(None)]
        self.findings: set[Finding] = set()
        self._scope_names: dict[int, set[str]] = {}

    def report(self, rule_id: str, n: Node, message: str) -> None:
        rule = self.rules.get(rule_id)
        if rule is not None and rule.status == "active":
            self.findings.add(Finding(self.path, n.start_point[0] + 1, rule_id, message, rule.severity or "warning"))

    def scope_names(self) -> set[str]:
        scope = self.frames[-1].func or self.root
        if scope.id not in self._scope_names:
            self._scope_names[scope.id] = names_lower(scope, _NAME_TYPES)
        return self._scope_names[scope.id]

    def handles_pagination(self, n: Node) -> bool:
        names = names_lower(n, _NAME_TYPES)
        return bool(names & CS_TOKEN_KEYS) or any(x.endswith("paginator") or x == "iterablebypage" for x in names)

    # -- functions and loops ----------------------------------------------

    def visit_function(self, n: Node) -> None:
        callback = _stream_callback(n) if n.type == "lambda_expression" else None
        if n.type == "lambda_expression" and not callback:
            # A lambda that is not a per-element callback keeps the enclosing loops.
            self.frames.append(Frame(self.frames[-1].func, list(self.frames[-1].loops)))
        else:
            self.frames.append(Frame(n, [Loop(callback, True)] if callback else []))
        super().visit_function(n)
        self.frames.pop()

    def _loop(self, loop: Loop, nodes: list[Node | None]) -> None:
        self.frames[-1].loops.append(loop)
        for c in nodes:
            if c is not None:
                self.visit(c)
        self.frames[-1].loops.pop()

    def visit_for_statement(self, n: Node) -> None:
        init = n.child_by_field_name("init")
        if init is not None:
            self.visit(init)
        self._loop(Loop("for-loop", not self.handles_pagination(n)),
                   [n.child_by_field_name("condition"), n.child_by_field_name("update"), n.child_by_field_name("body")])

    def visit_enhanced_for_statement(self, n: Node) -> None:
        value = n.child_by_field_name("value")
        if value is not None:
            self.visit(value)  # evaluated once
        pages = (obj := self.resolve(value)) is not None and obj.kind == AWS_PAGINATOR
        self._loop(Loop("for-each loop", not (pages or self.handles_pagination(n))), [n.child_by_field_name("body")])

    def visit_while_statement(self, n: Node) -> None:
        self._loop(Loop("while-loop", not self.handles_pagination(n)), list(n.named_children))

    def visit_do_statement(self, n: Node) -> None:
        self._loop(Loop("do-while loop", not self.handles_pagination(n)), list(n.named_children))

    def _per_item(self) -> Loop | None:
        loops = [l for l in self.frames[-1].loops if l.per_item]
        return loops[-1] if loops else None

    # -- calls ------------------------------------------------------------

    def visit_method_invocation(self, n: Node) -> None:
        self.check_creation(n)
        self.check_call(n)
        self.generic_visit(n)

    def check_creation(self, n: Node) -> None:
        obj = self.creation(n)
        if obj is None:
            return
        label = f"{aws.service_label(obj.service)} client" if obj.kind == AWS_CLIENT else f"{obj.service} client"
        frame = self.frames[-1]
        if frame.loops:
            self.report("CS-004", n, f"New {label} created inside {frame.loops[-1].kind}")
        elif name := _handler_name(frame.func):
            kind = "Lambda handler" if obj.kind == AWS_CLIENT else "function handler"
            self.report("CS-004", n, f"New {label} created inside {kind} '{name}'")

    def check_call(self, n: Node) -> None:
        recv = self.resolve(n.child_by_field_name("object"))
        if recv is None:
            return
        method = text(n.child_by_field_name("name"))
        args = n.child_by_field_name("arguments")
        if recv.kind == AWS_CLIENT:
            if method in AWS_NON_API or method.endswith("Paginator"):
                return
            svc = aws.service_label(recv.service)
            loop = self._per_item()
            if loop and not ts_sdk.aws_is_batch(method):
                self.report("CS-001", n, f"{svc} {method} called inside {loop.kind}")
            if ts_sdk.aws_is_paginated(method):
                arg_names = names_lower(args, _NAME_TYPES) if args is not None else set()
                if (arg_names | self.scope_names()) & (CS_TOKEN_KEYS | CS_PAGE_SIZE_KEYS):
                    return
                if not any(x.endswith("paginator") for x in self.scope_names()):
                    self.report("CS-003", n, f"{svc} {method} called without pagination; only the first page of results is read")
        elif recv.kind in AZURE_KINDS:
            if (method in AZURE_SUB_METHODS or SUB_CLIENT_GETTER.match(method) or method in AZURE_LAZY_METHODS
                    or method == "close" or (method.startswith("get") and method not in AZURE_NETWORK_GETTERS)):
                return
            loop = self._per_item()
            if loop and method.removesuffix("WithResponse") not in AZURE_BATCH_METHODS:
                self.report("CS-001", n, f"{recv.service} {method} called inside {loop.kind}")


def analyze(source: str, path: str, rules: dict[str, Rule]) -> list[Finding]:
    root = _parser().parse(source.encode("utf-8")).root_node
    imports = _Imports(root)
    if not (imports.aws or imports.azure):
        return []
    bindings: dict = {}
    for _ in range(2):  # two passes so fields assigned later in the file resolve
        BindingCollector(root, imports, bindings).visit(root)
    detector = SmellDetector(path, rules, root=root, imports=imports, bindings=bindings)
    detector.visit(root)
    return sorted(detector.findings)
