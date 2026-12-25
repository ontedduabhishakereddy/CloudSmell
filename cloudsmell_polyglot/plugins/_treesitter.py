"""Shared pieces for the tree-sitter based plugins (Java, C#)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from tree_sitter import Node

from .python import aws

CS_TOKEN_KEYS = {k.lower() for k in aws.TOKEN_KEYS} | {"continuationtoken", "hasmoreresults", "nextpagetoken"}
CS_PAGE_SIZE_KEYS = {k.lower() for k in aws.PAGE_SIZE_KWARGS} | {"maxitemcount", "maxpagesize", "pagesizehint"}


def text(node: Node | None) -> str:
    return node.text.decode("utf-8") if node is not None else ""


def walk(node: Node):
    stack = [node]
    while stack:
        n = stack.pop()
        yield n
        stack.extend(reversed(n.children))


def names_lower(node: Node, types: tuple[str, ...]) -> set[str]:
    """Lower-cased identifiers under node (Java and C# use camelCase / PascalCase for the same keys)."""
    return {text(n).lower() for n in walk(node) if n.type in types}


def syntax_errors(root: Node, source: str, limit: int = 3) -> list[tuple[int, str]]:
    """(1-based line, description) of the first syntax errors in a parsed tree."""
    lines = source.splitlines()
    out: list[tuple[int, str]] = []
    stack = [root]
    while stack and len(out) < limit:
        n = stack.pop()
        if n.is_missing or n.type == "ERROR":
            row = n.start_point[0]
            what = f"missing '{n.type}'" if n.is_missing else "unexpected code"
            out.append((row + 1, f"{what}: {lines[row].strip()[:160] if row < len(lines) else ''}"))
            continue
        if n.has_error:
            stack.extend(reversed(n.children))
    return out


@dataclass(frozen=True)
class SdkObj:
    kind: str  # aws-client | aws-paginator | azure-client | azure-sub-client | azure-lazy
    service: str | None  # boto3 service name for AWS, display label for Azure


AWS_CLIENT, AWS_PAGINATOR = "aws-client", "aws-paginator"
AZ_CLIENT, AZ_SUB, AZ_LAZY = "azure-client", "azure-sub-client", "azure-lazy"
AZURE_KINDS = (AZ_CLIENT, AZ_SUB, AZ_LAZY)


@dataclass
class Loop:
    kind: str
    per_item: bool


@dataclass
class Frame:
    func: Node | None
    loops: list[Loop] = field(default_factory=list)


def strip_async(name: str) -> str:
    return name[: -len("Async")] if name.endswith("Async") and len(name) > 5 else name


def azure_label(name: str, labels: dict[str, str]) -> str | None:
    """Display label for an Azure class name, by its prefix (BlobContainerClient -> Azure Blob Storage)."""
    for prefix, label in labels.items():
        if name.startswith(prefix):
            return label
    return None


SUB_CLIENT_GETTER = re.compile(r"^[Gg]et\w*Client$")  # getBlobContainerClient / GetBlobClient
