"""AWS SDK (boto3) knowledge used by the Python rules."""

SERVICE_NAMES = {
    "s3": "S3",
    "dynamodb": "DynamoDB",
    "sqs": "SQS",
    "sns": "SNS",
    "lambda": "Lambda",
    "ec2": "EC2",
    "iam": "IAM",
    "logs": "CloudWatch Logs",
    "cloudwatch": "CloudWatch",
    "ssm": "SSM",
    "secretsmanager": "Secrets Manager",
    "kinesis": "Kinesis",
    "firehose": "Firehose",
    "events": "EventBridge",
    "cloudformation": "CloudFormation",
    "rds": "RDS",
    "ecs": "ECS",
    "kms": "KMS",
    "stepfunctions": "Step Functions",
    "glue": "Glue",
    "athena": "Athena",
}

# Client methods that do not call a cloud API.
CLIENT_NON_API = {
    "can_paginate",
    "close",
    "exceptions",
    "generate_presigned_post",
    "generate_presigned_url",
    "get_paginator",
    "get_waiter",
    "meta",
}

# Resource methods that do not call a cloud API. Capitalized names
# (Table, Bucket, Object, ...) are sub-resource constructors and are local too.
RESOURCE_NON_API = {
    "batch_writer",
    "get_available_subresources",
    "meta",
}

# Methods on resource collections (bucket.objects.all()) that return a lazy,
# auto-paginating iterator.
COLLECTION_METHODS = {"all", "filter", "limit", "page_size"}

# Operations that already send many items in one request.
BATCH_OPERATIONS = {
    "change_message_visibility_batch",
    "delete_message_batch",
    "delete_objects",
    "delete_parameters",
    "get_parameters",
    "publish_batch",
    "put_events",
    "put_metric_data",
    "put_record_batch",
    "put_records",
    "send_message_batch",
    "transact_get_items",
    "transact_write_items",
}

# Operations that return one page of results plus a continuation token.
PAGINATED_OPERATIONS = {
    # S3
    "list_objects", "list_objects_v2", "list_object_versions",
    "list_multipart_uploads", "list_parts",
    # DynamoDB
    "scan", "query", "list_tables",
    # Lambda
    "list_functions", "list_versions_by_function", "list_aliases",
    "list_event_source_mappings", "list_layers",
    # SQS / SNS
    "list_queues", "list_dead_letter_source_queues",
    "list_topics", "list_subscriptions", "list_subscriptions_by_topic",
    # EC2
    "describe_instances", "describe_volumes", "describe_snapshots",
    "describe_security_groups", "describe_subnets", "describe_vpcs",
    # IAM
    "list_users", "list_roles", "list_policies", "list_groups",
    "list_access_keys", "list_attached_role_policies",
    # CloudWatch / Logs
    "describe_log_groups", "describe_log_streams", "filter_log_events",
    "list_metrics", "describe_alarms", "get_metric_data",
    # SSM / Secrets Manager / KMS
    "get_parameters_by_path", "describe_parameters", "list_secrets", "list_keys",
    # Kinesis / CloudFormation / RDS / ECS / Step Functions / Glue / Athena
    "list_streams", "list_shards", "list_stacks", "describe_stacks",
    "list_stack_resources", "describe_db_instances", "describe_db_snapshots",
    "list_clusters", "list_services", "list_tasks", "list_executions",
    "list_state_machines", "get_tables", "get_databases", "get_query_results",
}

# Keys and parameters that show pagination is being handled.
TOKEN_KEYS = {
    "ContinuationToken", "ExclusiveStartKey", "IsTruncated", "KeyMarker",
    "LastEvaluatedKey", "Marker", "NextContinuationToken", "NextKeyMarker",
    "NextMarker", "NextPartNumberMarker", "NextToken", "NextUploadIdMarker",
    "NextVersionIdMarker", "PaginationToken", "PartNumberMarker",
    "StartingToken", "UploadIdMarker", "VersionIdMarker", "nextToken",
}

# Parameters that request an explicit page size; reading one page is then
# intentional.
PAGE_SIZE_KWARGS = {
    "Limit", "MaxItems", "MaxKeys", "MaxParts", "MaxRecords", "MaxResults",
    "MaxUploads", "PageSize",
}

HANDLER_NAMES = {"handler", "lambda_handler"}
EVENT_PARAMS = {"event", "evt", "_event"}
CONTEXT_PARAMS = {"context", "ctx", "_context", "_ctx"}


def service_label(service: str | None) -> str:
    if not service:
        return "AWS"
    return SERVICE_NAMES.get(service, service.upper())
