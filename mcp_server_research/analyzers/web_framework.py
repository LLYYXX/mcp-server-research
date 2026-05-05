"""Detect web framework usage."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..constants import WEB_FRAMEWORK_PATTERNS
from ..file_iter import iter_source_files


def analyze_web_framework(repo_path: Path) -> dict[str, Any]:
    frameworks_found: set[str] = set()

    for f in iter_source_files(repo_path):
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue

        for fw_name, patterns in WEB_FRAMEWORK_PATTERNS.items():
            for pat in patterns:
                if re.search(pat, text, re.MULTILINE):
                    frameworks_found.add(fw_name)
                    break

    return {
        "has_web_framework": len(frameworks_found) > 0,
        "web_frameworks": ";".join(sorted(frameworks_found)),
        "web_framework_score": len(frameworks_found),
        "web_framework_signals": "; ".join(sorted(frameworks_found)),
    }
