"""Shared source file iterator with consistent directory exclusions."""

from __future__ import annotations

from pathlib import Path
from typing import Iterator

from .constants import ALL_SOURCE_EXTS, EXCLUDED_DIRS, MAX_FILE_SIZE


def iter_source_files(
    repo_path: Path,
    extensions: set[str] | None = None,
) -> Iterator[Path]:
    """Yield source files under *repo_path*, skipping excluded directories."""
    exts = extensions or ALL_SOURCE_EXTS
    for f in repo_path.rglob("*"):
        if not f.is_file() or f.suffix not in exts:
            continue
        try:
            if f.stat().st_size > MAX_FILE_SIZE:
                continue
        except OSError:
            continue
        parts = f.relative_to(repo_path).parts
        if any(p in EXCLUDED_DIRS or p.startswith(".") for p in parts):
            continue
        yield f
