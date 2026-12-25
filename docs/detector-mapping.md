# Detector mapping: CloudSmell rules vs. public detectors

This doc lists the public detectors that overlap with each CloudSmell rule,
so we credit existing work and do not claim to have invented rules we did not
invent. Sources were checked on 2026-11-17.

**Abbreviations:** "CodeGuru" means the Amazon CodeGuru / Amazon Q Developer
Detector Library (`docs.aws.amazon.com/codeguru/detector-library/`).

## Summary

| Rule | Status in v0.1 | Prior public detector? | What CloudSmell adds |
|------|----------------|------------------------|--------------------------|
| CS-001 N+1 cloud calls | Implemented (Python, TypeScript, Java, C#) | Yes, Java only (CodeGuru) | Python version; covers clients, resources, resource collections and comprehensions |
| CS-002 Full scan | Planned | Partial (Infrawise flags every Scan) | Not implemented yet |
| CS-003 Missing pagination | Implemented (Python, TypeScript, Java, C#) | Yes (CodeGuru Java, SonarQube Python) | Same idea, nothing new to claim |
| CS-004 Client per call | Implemented (Python, TypeScript, Java, C#) | Yes (CodeGuru Python + Java, SonarQube Python) | Also flags clients created inside loops |
| CS-005 Billed sleep / poll | Planned | Yes (CodeGuru Python + Java, SonarQube Python) | Not implemented yet |
| CS-006 Chained calls | Planned | Related (CodeGuru Java) | Not implemented yet |

**TypeScript (added 2026-11-19), Java and C# (added 2026-11-22):** CS-001,
CS-003 and CS-004 also run on TypeScript (AWS SDK for JavaScript v3, Azure SDK),
Java (AWS SDK for Java v2, Azure SDK) and C# (AWS SDK for .NET, Azure SDK
including Cosmos DB). For Java, the CodeGuru Java detectors listed below cover
the same ideas, so the Java rules are not new. Overlap with public
JavaScript/TypeScript and C# detectors has not been checked yet and is a
follow-up for this document.

## CS-001: N+1 cloud calls

| Tool | Detector | ID | Language | Overlap |
|------|----------|----|----------|---------|
| CodeGuru | Batch operations preferred over looping | `java/batches-preferred-over-loops@v1.0` | Java | Same idea: a single-item call in a loop when a batch API exists. No Python equivalent in the current CodeGuru Python index. |

URL: https://docs.aws.amazon.com/codeguru/detector-library/java/batches-preferred-over-loops/

## CS-002: Full scan (planned)

| Tool | Detector | ID | Language | Overlap |
|------|----------|----|----------|---------|
| Infrawise (open source) | "Full table scan" finding | not shown | Python / TS / JS | Flags every DynamoDB Scan. It does not check whether a key query exists. |

No CodeGuru detector for DynamoDB scans was found (Python or Java).

URL: https://sidd27.github.io/infrawise/use-cases/dynamodb-scans/

## CS-003: Missing pagination

| Tool | Detector | ID | Language | Overlap |
|------|----------|----|----------|---------|
| CodeGuru | Missing pagination | `java/missing-pagination@v1.0` | Java | Same idea: only the first page is read. |
| CodeGuru | Manual pagination | `java/manual-pagination` | Java | Related: recommends auto-pagination over manual token loops. |
| CodeGuru | Missing pagination (Python) | unverified | Python | Listed in search results, but the page returns 404 and it is not in the current Python index. |
| SonarQube | boto3 operations that support pagination should be performed using paginators or manual pagination handling | `S7622` | Python | Direct overlap. |

URLs:
- https://docs.aws.amazon.com/codeguru/detector-library/java/missing-pagination/
- https://docs.aws.amazon.com/codeguru/detector-library/java/manual-pagination/
- https://community.sonarsource.com/t/rules-for-serverless-aws-usage-with-python/147170

## CS-004: Client per call

| Tool | Detector | ID | Language | Overlap |
|------|----------|----|----------|---------|
| CodeGuru | AWS client not reused in a Lambda function | `python/lambda-client-reuse@v1.0` | Python | Direct overlap for the Lambda handler case. Does not cover clients created in loops. |
| CodeGuru | AWS Lambda client not reused | `java/aws-client-per-invocation@v1.0` | Java | Same idea. |
| CodeGuru | AWS client not reused in a Lambda function | `java/lambda-client-reuse` | Java | Same idea. |
| SonarQube | Reusable resources should be initialized at construction time of Lambda functions | `S6243` | Python | Direct overlap for the handler case. |
| AWS Lambda docs | "Initialize SDK clients and database connections outside of the function handler" | n/a | Guidance | The source best practice. |

URLs:
- https://docs.aws.amazon.com/codeguru/detector-library/python/lambda-client-reuse/
- https://docs.aws.amazon.com/codeguru/detector-library/java/aws-client-per-invocation/
- https://docs.aws.amazon.com/codeguru/detector-library/java/lambda-client-reuse/
- https://docs.aws.amazon.com/lambda/latest/dg/best-practices.html

## CS-005: Billed sleep / poll (planned)

| Tool | Detector | ID | Language | Overlap |
|------|----------|----|----------|---------|
| CodeGuru | Inefficient polling of AWS resource | `python/aws-polling-instead-of-waiter@v1.0` | Python | Direct overlap: a while loop with a describe call and time.sleep instead of a waiter. |
| CodeGuru | Inefficient polling of AWS resource | `java/aws-polling-instead-of-waiter` | Java | Same idea. |
| SonarQube | AWS waiters should be used instead of custom polling loops | `S7621` | Python | Direct overlap. |

## CS-006: Chained calls (planned)

| Tool | Detector | ID | Language | Overlap |
|------|----------|----|----------|---------|
| CodeGuru | Inefficient chain of AWS API calls | `java/aws-inefficient-chain@v1.0` | Java | Close: a chain that one better API call can replace (e.g. getObject then metadata becomes getObjectMetadata). It is about choosing a better API, not batching. |
| CodeGuru | Batch request with unchecked failures | `python/aws-unchecked-batch-failures` | Python | Related only: checks failures in batch results. |

## Prior research

Mukherjee, Tripp, Liblit, Wilson. *Static Analysis for AWS Best Practices in
Python Code*. ECOOP 2022. https://pages.cs.wisc.edu/~liblit/ecoop-2022/
This is the research behind CodeGuru's boto3 rules, including pagination,
polling and batching rules.

## Checked, no overlap found

- **Semgrep registry:** boto3 / Lambda rules are security-only (e.g. `python.boto3.security.hardcoded-token`). No cost or performance rules.
- **pylint, ruff, bandit:** no boto3 rules for these patterns.
