"""Tree-sitter based detectors for C#: CS-001, CS-003, CS-004.

AWS SDK for .NET (Amazon.*: AmazonS3Client, IAmazonDynamoDB, ...) and the Azure
SDK (Microsoft.Azure.Cosmos, Azure.Storage.*, Azure.Messaging.*, ...). Same
design as the other plugins: record which variables, fields, properties and
parameters hold SDK clients (by value, or by declared type, so clients injected
through a constructor are found), then walk the code with a stack of methods
and loops. Lambdas passed to LINQ / Parallel.ForEach (ids.Select(id => ...))
count as loops.
"""

from __future__ import annotations

import re
from functools import lru_cache

import tree_sitter_c_sharp as tscs
from tree_sitter import Language, Node, Parser

from ...catalog import Rule
from ...models import Finding
from ..python import aws
from ..typescript import sdk as ts_sdk
from .._treesitter import (
    AWS_CLIENT, AWS_PAGINATOR, AZ_CLIENT, AZ_LAZY, AZ_SUB, AZURE_KINDS, CS_PAGE_SIZE_KEYS, CS_TOKEN_KEYS,
    SUB_CLIENT_GETTER, Frame, Loop, SdkObj, azure_label, names_lower, strip_async,
    syntax_errors as _syntax_errors, text, walk,
)

# AmazonXClient / IAmazonX -> boto3 service name.
AWS_SERVICES = {
    "S3": "s3", "DynamoDB": "dynamodb", "SQS": "sqs", "SimpleNotificationService": "sns",
    "Kinesis": "kinesis", "KinesisFirehose": "firehose", "CloudWatch": "cloudwatch", "CloudWatchLogs": "logs",
    "SimpleSystemsManagement": "ssm", "SecretsManager": "secretsmanager", "Lambda": "lambda", "EC2": "ec2",
    "StepFunctions": "stepfunctions", "EventBridge": "events", "SimpleEmailServiceV2": "sesv2",
    "SimpleEmailService": "ses", "KeyManagementService": "kms", "Athena": "athena", "Glue": "glue",
    "ECS": "ecs", "RDS": "rds", "CloudFormation": "cloudformation", "IdentityManagementService": "iam",
}
_AWS_CLASS = re.compile(r"^(?:Amazon(\w+)Client|IAmazon(\w+))$")

AZURE_CLIENTS = {  # class -> label; root clients that open a connection / HTTP pipeline
    "CosmosClient": "Azure Cosmos DB",
    "BlobServiceClient": "Azure Blob Storage", "BlobContainerClient": "Azure Blob Storage",
    "BlobClient": "Azure Blob Storage", "BlockBlobClient": "Azure Blob Storage",
    "QueueServiceClient": "Azure Queue Storage", "QueueClient": "Azure Queue Storage",
    "TableServiceClient": "Azure Table Storage", "TableClient": "Azure Table Storage",
    "ServiceBusClient": "Azure Service Bus", "EventHubProducerClient": "Azure Event Hubs",
    "EventHubConsumerClient": "Azure Event Hubs", "SecretClient": "Azure Key Vault",
}
AZURE_SUB_TYPES = {"Container": "Azure Cosmos DB", "Database": "Azure Cosmos DB",
                   "ServiceBusSender": "Azure Service Bus", "ServiceBusReceiver": "Azure Service Bus"}
AZURE_SUB_METHODS = {"GetContainer", "GetDatabase", "CreateSender", "CreateReceiver"}
AZURE_LAZY_METHODS = {"GetItemQueryIterator", "GetItemQueryStreamIterator", "GetItemLinqQueryable"}
AZURE_BATCH_METHODS = {"ReadManyItems", "ReadManyItemsStream", "CreateTransactionalBatch", "Execute",
                       "SendMessages", "Send", "SubmitTransaction", "DeleteBlobs", "SetBlobsAccessTier", "SubmitBatch"}
AZURE_NON_API = {"Dispose", "DisposeAsync", "ToString"}
AWS_NON_API = {"Dispose", "Paginators", "Config", "ToString"}
LINQ_CALLBACKS = {"Select", "SelectMany", "Where", "ForEach", "ForEachAsync", "Any", "All", "Aggregate",
                  "Sum", "Count", "First", "FirstOrDefault", "OrderBy", "ToDictionary"}
HANDLER_NAMES = {"FunctionHandler", "Handler", "Handle", "HandleAsync", "HandleRequest"}
HANDLER_PARAM_TYPES = {"ILambdaContext", "FunctionContext", "ExecutionContext"}
HANDLER_ATTRIBUTES = {"Function", "FunctionName", "LambdaFunction"}
_NAME_TYPES = ("identifier",)
_FUNCTIONS = ("method_declaration", "constructor_declaration", "local_function_statement", "lambda_expression",
              "anonymous_method_expression")
_WRAPPERS = ("parenthesized_expression", "await_expression", "cast_expression")


@lru_cache(maxsize=None)
def _parser() -> Parser:
    return Parser(Language(tscs.language()))


def syntax_errors(source: str, path: str = "") -> list[tuple[int, str]]:
    return _syntax_errors(_parser().parse(source.encode("utf-8")).root_node, source)


def _unwrap(n: Node | None) -> Node | None:
    while n is not None and n.type in _WRAPPERS and n.named_children:
        n = n.named_children[-1]
    return n


def _simple_name(n: Node | None) -> str:
    """'AmazonS3Client' for AmazonS3Client / Amazon.S3.AmazonS3Client / List<T> -> 'List'."""
    if n is None:
        return ""
    if n.type == "generic_name":
        return text(n.named_children[0])
    if n.type in ("qualified_name", "member_access_expression"):
        return _simple_name(n.named_children[-1])
    if n.type == "nullable_type":
        return _simple_name(n.named_children[0])
    return text(n)


def _member(fn: Node | None) -> tuple[Node | None, str]:
    """(receiver, method name) of an invocation's function part."""
    if fn is not None and fn.type == "member_access_expression":
        return fn.child_by_field_name("expression"), _simple_name(fn.child_by_field_name("name"))
    if fn is not None and fn.type == "conditional_access_expression":  # client?.GetItemAsync(...)
        binding = next((c for c in fn.named_children if c.type == "member_binding_expression"), None)
        return fn.named_children[0], _simple_name(binding.named_children[-1]) if binding is not None else ""
    return None, _simple_name(fn)


def _key(n: Node | None) -> str | None:
    """Binding key for an identifier or this.x / Db property access."""
    n = _unwrap(n)
    if n is None:
        return None
    if n.type == "identifier":
        return text(n)
    if n.type == "member_access_expression" and _unwrap(n.child_by_field_name("expression")).type == "this_expression":
        return _simple_name(n.child_by_field_name("name"))
    return None


class _Usings:
    def __init__(self, root: Node):
        names = [text(c) for n in walk(root) if n.type == "using_directive"
                 for c in n.named_children if c.type in ("qualified_name", "identifier")]
        self.aws = any(n == "Amazon" or n.startswith("Amazon.") for n in names)
        self.azure = any(n.startswith(("Azure.", "Microsoft.Azure.Cosmos")) for n in names)
        self.cosmos = any(n.startswith("Microsoft.Azure.Cosmos") for n in names)

    def aws_service(self, cls: str) -> str | None:
        if not self.aws:
            return None
        m = _AWS_CLASS.match(cls)
        return AWS_SERVICES.get(m.group(1) or m.group(2)) if m else None

    def azure_client(self, cls: str) -> str | None:
        return AZURE_CLIENTS.get(cls) if self.azure else None

    def azure_sub(self, cls: str) -> str | None:
        if not self.azure:
            return None
        if cls in ("Container", "Database"):
            return AZURE_SUB_TYPES[cls] if self.cosmos else None
        return AZURE_SUB_TYPES.get(cls)


class _Base:
    def __init__(self, root: Node, usings: _Usings, bindings: dict):
        self.root, self.usings, self.bindings = root, usings, bindings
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

    def lookup(self, name: str) -> SdkObj | None:
        for scope in reversed(self.func_stack):
            obj = self.bindings.get(scope.id, {}).get(name)
            if obj:
                return obj
        return self.bindings.get(None, {}).get(name)

    def by_type(self, type_node: Node | None) -> SdkObj | None:
        cls = _simple_name(type_node)
        if svc := self.usings.aws_service(cls):
            return SdkObj(AWS_CLIENT, svc)
        if label := self.usings.azure_client(cls):
            return SdkObj(AZ_CLIENT, label)
        if label := self.usings.azure_sub(cls):
            return SdkObj(AZ_SUB, label)
        return None

    def creation(self, n: Node | None) -> SdkObj | None:
        """SdkObj if n is `new AmazonXClient(...)` or `new <Azure client>(...)`."""
        n = _unwrap(n)
        if n is None or n.type != "object_creation_expression":
            return None
        cls = _simple_name(n.child_by_field_name("type"))
        if cls.startswith("IAmazon"):
            return None
        if svc := self.usings.aws_service(cls):
            return SdkObj(AWS_CLIENT, svc)
        if label := self.usings.azure_client(cls):
            return SdkObj(AZ_CLIENT, label)
        return None

    def resolve(self, n: Node | None) -> SdkObj | None:
        n = _unwrap(n)
        if n is None:
            return None
        key = _key(n)
        if key:
            return self.lookup(key)
        created = self.creation(n)
        if created:
            return created
        if n.type == "member_access_expression":
            # client.Paginators.ListObjectsV2(...) is an invocation; .Responses / .S3Objects on it are handled by the caller.
            return None
        if n.type != "invocation_expression":
            return None
        recv_node, method = _member(n.child_by_field_name("function"))
        recv_node = _unwrap(recv_node)
        # client.Paginators.X(request)
        if recv_node is not None and recv_node.type == "member_access_expression" and \
                _simple_name(recv_node.child_by_field_name("name")) == "Paginators":
            owner = self.resolve(recv_node.child_by_field_name("expression"))
            if owner and owner.kind == AWS_CLIENT:
                return SdkObj(AWS_PAGINATOR, owner.service)
        recv = self.resolve(recv_node)
        if recv and recv.kind in (AZ_CLIENT, AZ_SUB):
            if method in AZURE_SUB_METHODS or SUB_CLIENT_GETTER.match(method):
                return SdkObj(AZ_SUB, recv.service)
            if method in AZURE_LAZY_METHODS:
                return SdkObj(AZ_LAZY, recv.service)
        return None


class BindingCollector(_Base):
    def bind(self, name: str, obj: SdkObj, module_wide: bool = False) -> None:
        scope = None if module_wide or not self.func_stack else self.func_stack[-1].id
        self.bindings.setdefault(scope, {})[name] = obj

    def _declaration(self, decl: Node, module_wide: bool) -> None:
        type_obj = self.by_type(decl.child_by_field_name("type"))
        for d in (c for c in decl.named_children if c.type == "variable_declarator"):
            name = d.child_by_field_name("name")
            value = next((c for c in d.named_children if (name is None or c.id != name.id) and c.type != "bracketed_argument_list"), None)
            if value is not None and value.type == "equals_value_clause":
                value = value.named_children[0] if value.named_children else None
            obj = self.resolve(value) or type_obj
            if obj and name is not None:
                self.bind(text(name), obj, module_wide)

    def visit_variable_declaration(self, n: Node) -> None:
        module_wide = n.parent is not None and n.parent.type in ("field_declaration", "event_field_declaration")
        self._declaration(n, module_wide)
        self.generic_visit(n)

    def visit_property_declaration(self, n: Node) -> None:
        obj = self.resolve(n.child_by_field_name("value")) or self.by_type(n.child_by_field_name("type"))
        if obj:
            self.bind(text(n.child_by_field_name("name")), obj, module_wide=True)
        self.generic_visit(n)

    def visit_parameter(self, n: Node) -> None:
        obj = self.by_type(n.child_by_field_name("type"))
        if obj:
            self.bind(text(n.child_by_field_name("name")), obj)

    def visit_assignment_expression(self, n: Node) -> None:
        obj = self.resolve(n.child_by_field_name("right"))
        key = _key(n.child_by_field_name("left"))
        if obj and key:
            # Assignments to fields (this.x or _x in a constructor) are class-wide.
            module_wide = key not in self.bindings.get(self.func_stack[-1].id if self.func_stack else None, {})
            self.bind(key, obj, module_wide=module_wide)
        self.generic_visit(n)


def _linq_callback(fn: Node) -> str | None:
    arg = fn.parent
    args = arg.parent if arg is not None and arg.type == "argument" else None
    call = args.parent if args is not None and args.type == "argument_list" else None
    if call is not None and call.type == "invocation_expression":
        recv, method = _member(call.child_by_field_name("function"))
        if method in LINQ_CALLBACKS or (method == "ForEach" and text(recv) == "Parallel") or \
                (method == "ForEachAsync" and text(recv) == "Parallel"):
            return f".{method}() callback"
    return None


def _handler_name(fn: Node | None) -> str | None:
    if fn is None or fn.type not in ("method_declaration", "local_function_statement"):
        return None
    name = text(fn.child_by_field_name("name"))
    if name in HANDLER_NAMES or name.endswith("Handler"):
        return name
    params = fn.child_by_field_name("parameters")
    for p in params.named_children if params is not None else []:
        if _simple_name(p.child_by_field_name("type")) in HANDLER_PARAM_TYPES:
            return name
    for attrs in (c for c in fn.named_children if c.type == "attribute_list"):
        if any(c.type == "attribute" and _simple_name(c.child_by_field_name("name")) in HANDLER_ATTRIBUTES
               for c in attrs.named_children):
            return name
    return None


class SmellDetector(_Base):
    def __init__(self, path: str, rules: dict[str, Rule], **kw):
        super().__init__(**kw)
        self.path, self.rules = path, rules
        self.frames = [Frame(None)]
        self.findings: set[Finding] = set()
        self._scope_names: dict[int, set[str]] = {}
        # Cosmos bulk mode: concurrent point operations are sent as bulk requests.
        self.cosmos_bulk = "allowbulkexecution" in names_lower(self.root, _NAME_TYPES)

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
        return bool(names & CS_TOKEN_KEYS) or "paginators" in names or "aspages" in names

    def visit_function(self, n: Node) -> None:
        callback = _linq_callback(n) if n.type in ("lambda_expression", "anonymous_method_expression") else None
        if n.type in ("lambda_expression", "anonymous_method_expression") and not callback:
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
        init = n.child_by_field_name("initializer")
        if init is not None:
            self.visit(init)
        self._loop(Loop("for-loop", not self.handles_pagination(n)),
                   [n.child_by_field_name("condition"), n.child_by_field_name("update"), n.child_by_field_name("body")])

    def visit_foreach_statement(self, n: Node) -> None:
        right = n.child_by_field_name("right")
        if right is not None:
            self.visit(right)
        is_await = any(c.type == "await" for c in n.children)
        r = _unwrap(right)
        # await foreach (var page in client.Paginators.ListObjectsV2(req).Responses) iterates pages.
        pages = r is not None and r.type == "member_access_expression" and \
            _simple_name(r.child_by_field_name("name")) == "Responses" and \
            (obj := self.resolve(r.child_by_field_name("expression"))) is not None and obj.kind == AWS_PAGINATOR
        pages = pages or (r is not None and r.type == "invocation_expression" and _member(r.child_by_field_name("function"))[1] == "AsPages")
        kind = "await foreach loop" if is_await else "foreach loop"
        self._loop(Loop(kind, not (pages or self.handles_pagination(n))), [n.child_by_field_name("body")])

    def visit_while_statement(self, n: Node) -> None:
        self._loop(Loop("while-loop", not self.handles_pagination(n)), list(n.named_children))

    def visit_do_statement(self, n: Node) -> None:
        self._loop(Loop("do-while loop", not self.handles_pagination(n)), list(n.named_children))

    def _per_item(self) -> Loop | None:
        loops = [l for l in self.frames[-1].loops if l.per_item]
        return loops[-1] if loops else None

    def visit_object_creation_expression(self, n: Node) -> None:
        obj = self.creation(n)
        if obj is not None:
            label = f"{aws.service_label(obj.service)} client" if obj.kind == AWS_CLIENT else f"{obj.service} client"
            frame = self.frames[-1]
            if frame.loops:
                self.report("CS-004", n, f"New {label} created inside {frame.loops[-1].kind}")
            elif name := _handler_name(frame.func):
                kind = "Lambda handler" if obj.kind == AWS_CLIENT else "function handler"
                self.report("CS-004", n, f"New {label} created inside {kind} '{name}'")
        self.generic_visit(n)

    def visit_invocation_expression(self, n: Node) -> None:
        self.check_call(n)
        self.generic_visit(n)

    def check_call(self, n: Node) -> None:
        recv_node, method = _member(n.child_by_field_name("function"))
        recv = self.resolve(recv_node)
        if recv is None or not method:
            return
        op = strip_async(method)
        args = n.child_by_field_name("arguments")
        if recv.kind == AWS_CLIENT:
            if op in AWS_NON_API:
                return
            svc = aws.service_label(recv.service)
            loop = self._per_item()
            if loop and not ts_sdk.aws_is_batch(op):
                self.report("CS-001", n, f"{svc} {method} called inside {loop.kind}")
            if ts_sdk.aws_is_paginated(op):
                arg_names = names_lower(args, _NAME_TYPES) if args is not None else set()
                if not ((arg_names | self.scope_names()) & (CS_TOKEN_KEYS | CS_PAGE_SIZE_KEYS)) and "paginators" not in self.scope_names():
                    self.report("CS-003", n, f"{svc} {method} called without pagination; only the first page of results is read")
        elif recv.kind == AZ_LAZY:
            if op != "ReadNext":
                return
            loop = self._per_item()
            if loop:
                self.report("CS-001", n, f"{recv.service} {method} called inside {loop.kind}")
            names = self.scope_names()
            if not names & (CS_TOKEN_KEYS | CS_PAGE_SIZE_KEYS):
                self.report("CS-003", n, f"{recv.service} {method} called without pagination; only the first page of results is read")
        elif recv.kind in AZURE_KINDS:
            if (op in AZURE_SUB_METHODS or SUB_CLIENT_GETTER.match(op) or op in AZURE_LAZY_METHODS
                    or method in AZURE_NON_API):
                return
            loop = self._per_item()
            bulk = self.cosmos_bulk and recv.service == "Azure Cosmos DB"
            if loop and op not in AZURE_BATCH_METHODS and not bulk:
                self.report("CS-001", n, f"{recv.service} {method} called inside {loop.kind}")


def analyze(source: str, path: str, rules: dict[str, Rule]) -> list[Finding]:
    root = _parser().parse(source.encode("utf-8")).root_node
    usings = _Usings(root)
    if not (usings.aws or usings.azure):
        return []
    bindings: dict = {}
    for _ in range(2):
        BindingCollector(root, usings, bindings).visit(root)
    detector = SmellDetector(path, rules, root=root, usings=usings, bindings=bindings)
    detector.visit(root)
    return sorted(detector.findings)
