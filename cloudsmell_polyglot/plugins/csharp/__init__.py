"""C# plugin: AWS SDK for .NET and common Azure SDK clients (incl. Cosmos DB)."""

from .analyzer import analyze, syntax_errors

__all__ = ["analyze", "syntax_errors"]
