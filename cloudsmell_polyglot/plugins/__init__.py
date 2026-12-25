"""Per-language plugins. Each maps a file extension to an analyze() function."""

from __future__ import annotations

from typing import Callable

from ..catalog import Rule
from ..models import Finding
from .python import analyze as analyze_python
from .typescript import analyze as analyze_typescript
from .java import analyze as analyze_java
from .csharp import analyze as analyze_csharp

Analyzer = Callable[[str, str, dict[str, Rule]], list[Finding]]

PLUGINS: dict[str, Analyzer] = {
    ".py": analyze_python,
    ".ts": analyze_typescript,
    ".tsx": analyze_typescript,
    ".mts": analyze_typescript,
    ".cts": analyze_typescript,
    ".java": analyze_java,
    ".cs": analyze_csharp,
}
