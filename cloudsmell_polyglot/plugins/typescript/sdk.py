"""SDK knowledge for the TypeScript rules: AWS SDK for JavaScript v3 (@aws-sdk/*)
and the common Azure SDK clients (@azure/*).

AWS operation lists are shared with the Python plugin (plugins/python/aws.py);
operation names are converted between PascalCase (GetItemCommand), camelCase
(getItem) and boto3's snake_case (get_item) so one list serves both languages.
"""

from __future__ import annotations

import re

from ..python import aws

# -- AWS ---------------------------------------------------------------------

AWS_CLIENT_PREFIX = "@aws-sdk/client-"
AWS_LIB_DYNAMODB = "@aws-sdk/lib-dynamodb"

# Package suffix (after @aws-sdk/client-) -> boto3 service name, where they differ.
AWS_SERVICE_ALIASES = {
    "cloudwatch-logs": "logs",
    "eventbridge": "events",
    "sfn": "stepfunctions",
    "secrets-manager": "secretsmanager",
}

# Methods on a v3 client that are not cloud API calls.
AWS_CLIENT_NON_API = {"send", "destroy", "middlewareStack", "config"}

# lib-dynamodb command names that are batch or transactional (not in boto3's list).
AWS_EXTRA_BATCH = {"transact_get", "transact_write"}


def aws_service(package: str) -> str:
    """'@aws-sdk/client-secrets-manager' -> 'secretsmanager'."""
    if package == AWS_LIB_DYNAMODB:
        return "dynamodb"
    suffix = package[len(AWS_CLIENT_PREFIX):]
    return AWS_SERVICE_ALIASES.get(suffix, suffix.replace("-", ""))


def is_aws_package(package: str) -> bool:
    return package.startswith(AWS_CLIENT_PREFIX) or package == AWS_LIB_DYNAMODB


def snake(name: str) -> str:
    """'ListObjectsV2' or 'listObjectsV2' -> 'list_objects_v2'."""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def aws_is_batch(op: str) -> bool:
    s = snake(op)
    return s.startswith("batch_") or s in aws.BATCH_OPERATIONS or s in AWS_EXTRA_BATCH


def aws_is_paginated(op: str) -> bool:
    return snake(op) in aws.PAGINATED_OPERATIONS


# -- Azure -------------------------------------------------------------------

AZURE_SERVICES = {
    "@azure/storage-blob": "Azure Blob Storage",
    "@azure/storage-queue": "Azure Queue Storage",
    "@azure/data-tables": "Azure Table Storage",
    "@azure/cosmos": "Azure Cosmos DB",
    "@azure/service-bus": "Azure Service Bus",
    "@azure/event-hubs": "Azure Event Hubs",
    "@azure/keyvault-secrets": "Azure Key Vault",
}

# Static constructors that build a new client (and its HTTP pipeline).
AZURE_STATIC_CONSTRUCTORS = {"fromConnectionString", "fromURL"}

# Methods and properties that return a sub-client without a network call.
AZURE_SUB_CLIENT_METHODS = {"database", "container", "item", "createSender", "createReceiver"}
AZURE_SUB_CLIENT_PROPERTIES = {"items", "containers", "databases", "scripts"}
AZURE_SUB_CLIENT_PATTERN = re.compile(r"^get\w*Client$")  # getContainerClient, getBlobClient, ...

# Methods that return a lazy iterator; the network call happens when it is read.
AZURE_LAZY_METHODS = {"query", "readAll", "byPage"}

# Methods that are not cloud API calls.
AZURE_NON_API = {"close", "toString", "toJSON"}

# Methods that send many items in one request.
AZURE_BATCH_METHODS = {
    "bulk", "batch",                      # Cosmos DB
    "sendMessages",                       # Service Bus (accepts an array or a batch)
    "sendBatch",                          # Event Hubs
    "submitBatch", "deleteBlobs", "setBlobsAccessTier",  # Blob batch
    "submitTransaction",                  # Table storage
}

# Names showing that a function follows Azure continuation (paging) state.
AZURE_TOKEN_KEYS = {"continuationToken", "hasMoreResults"}
AZURE_PAGE_SIZE_KEYS = {"maxPageSize", "maxItemCount"}

# -- handlers ----------------------------------------------------------------

HANDLER_NAMES = {"handler", "lambdaHandler", "main"}
EVENT_PARAMS = {"event", "evt", "_event"}
CONTEXT_PARAMS = {"context", "ctx", "_context", "_ctx"}
REQUEST_PARAMS = {"request", "req", "_request", "_req"}  # Azure Functions v4: (request, context)

# Array methods whose callback runs once per element.
ARRAY_CALLBACK_METHODS = {"map", "forEach", "flatMap", "filter", "reduce", "some", "every", "find", "findIndex"}

TOKEN_KEYS = set(aws.TOKEN_KEYS) | AZURE_TOKEN_KEYS
PAGE_SIZE_KEYS = set(aws.PAGE_SIZE_KWARGS) | AZURE_PAGE_SIZE_KEYS
