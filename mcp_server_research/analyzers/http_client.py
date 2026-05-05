"""Detect HTTP client library usage."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..constants import (
    HTTP_CLIENT_PATTERNS_PYTHON,
    HTTP_CLIENT_PATTERNS_JS,
    HTTP_CLIENT_PATTERNS_GO,
    PYTHON_EXTS, JS_TS_EXTS, GO_EXTS,
)
from ..file_iter import iter_source_files


def analyze_http_client(repo_path: Path) -> dict[str, Any]:
    import_count = 0
    call_count = 0
    libs_found: set[str] = set()
    signals: list[str] = []

    for f in iter_source_files(repo_path):
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue

        suffix = f.suffix
        if suffix in PYTHON_EXTS:
            patterns = HTTP_CLIENT_PATTERNS_PYTHON
        elif suffix in JS_TS_EXTS:
            patterns = HTTP_CLIENT_PATTERNS_JS
        elif suffix in GO_EXTS:
            patterns = HTTP_CLIENT_PATTERNS_GO
        else:
            continue

        for pat in patterns.get("imports", []):
            matches = re.findall(pat, text, re.MULTILINE)
            if matches:
                import_count += len(matches)
                for lib in patterns.get("libraries", []):
                    if lib.lower() in text.lower():
                        libs_found.add(lib)

        for pat in patterns.get("calls", []):
            matches = re.findall(pat, text, re.MULTILINE)
            call_count += len(matches)

    if libs_found:
        signals.append(f"libraries: {', '.join(sorted(libs_found))}")
    if import_count:
        signals.append(f"imports({import_count})")
    if call_count:
        signals.append(f"calls({call_count})")

    return {
        "has_http_client": import_count > 0 or call_count > 0,
        "http_client_import_count": import_count,
        "http_call_count": call_count,
        "http_client_libraries": ";".join(sorted(libs_found)),
        "http_client_signals": "; ".join(signals),
    }


