"""Detect local resource / local execution signals."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..constants import LOCAL_TOOLING_PATTERNS
from ..file_iter import iter_source_files


def analyze_local_tooling(repo_path: Path) -> dict[str, Any]:
    category_hits: dict[str, int] = {}
    signals: list[str] = []

    for f in iter_source_files(repo_path):
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue

        for category, patterns in LOCAL_TOOLING_PATTERNS.items():
            for pat in patterns:
                matches = re.findall(pat, text, re.MULTILINE | re.IGNORECASE)
                if matches:
                    category_hits[category] = category_hits.get(category, 0) + len(matches)

    for cat, cnt in sorted(category_hits.items()):
        signals.append(f"{cat}({cnt})")

    score = sum(min(cnt, 5) for cnt in category_hits.values())

    return {
        "has_local_tooling": len(category_hits) > 0,
        "local_tooling_score": score,
        "local_tooling_signals": "; ".join(signals),
    }


