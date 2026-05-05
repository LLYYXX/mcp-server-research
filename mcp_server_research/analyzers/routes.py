"""Count HTTP route definitions."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..constants import (
    ROUTE_PATTERNS_PYTHON, ROUTE_PATTERNS_JS,
    ROUTE_PATTERNS_GO, ROUTE_PATTERNS_JAVA,
    PYTHON_EXTS, JS_TS_EXTS, GO_EXTS, JAVA_EXTS,
)
from ..file_iter import iter_source_files


def analyze_routes(repo_path: Path) -> dict[str, Any]:
    total = 0
    patterns_found: list[str] = []

    for f in iter_source_files(repo_path):
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue

        suffix = f.suffix
        if suffix in PYTHON_EXTS:
            pats = ROUTE_PATTERNS_PYTHON
        elif suffix in JS_TS_EXTS:
            pats = ROUTE_PATTERNS_JS
        elif suffix in GO_EXTS:
            pats = ROUTE_PATTERNS_GO
        elif suffix in JAVA_EXTS:
            pats = ROUTE_PATTERNS_JAVA
        else:
            continue

        for pat in pats:
            matches = re.findall(pat, text, re.MULTILINE)
            if matches:
                total += len(matches)
                patterns_found.append(f"{pat}({len(matches)})")

    return {
        "route_count": total,
        "route_patterns_found": "; ".join(patterns_found),
    }
