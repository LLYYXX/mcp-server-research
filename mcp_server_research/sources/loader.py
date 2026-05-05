"""Auto-detect and load metadata files in various formats."""

from __future__ import annotations

import csv
import io
import json
import logging
import re
from pathlib import Path
from typing import Any

import pandas as pd

logger = logging.getLogger(__name__)


def load_file(path: Path) -> list[dict[str, Any]]:
    """Load a metadata file, auto-detecting format by extension and content."""
    path = Path(path)
    if not path.exists():
        logger.warning("File not found: %s", path)
        return []

    suffix = path.suffix.lower()
    try:
        if suffix == ".parquet":
            return _load_parquet(path)
        if suffix in (".json",):
            return _load_json(path)
        if suffix in (".jsonl", ".ndjson"):
            return _load_jsonl(path)
        if suffix in (".csv", ".tsv"):
            return _load_csv(path, delimiter="\t" if suffix == ".tsv" else ",")
        if suffix in (".yaml", ".yml"):
            return _load_yaml(path)
        if suffix in (".md", ".markdown"):
            return _load_markdown_table(path)
        # Fallback: try JSON, then JSONL, then CSV
        return _load_guess(path)
    except Exception as exc:
        logger.warning("Failed to load %s: %s", path, exc)
        return []


def discover_metadata_files(directory: Path) -> list[Path]:
    """Find all likely metadata files in a directory tree."""
    exts = {".json", ".jsonl", ".ndjson", ".csv", ".tsv",
            ".parquet", ".yaml", ".yml", ".md"}
    hits: list[Path] = []
    for f in sorted(directory.rglob("*")):
        if f.is_file() and f.suffix.lower() in exts:
            if not any(part.startswith(".") for part in f.parts):
                hits.append(f)
    return hits


# ── Format-specific loaders ─────────────────────────────────────────────

def _load_json(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if isinstance(data, list):
        return [r for r in data if isinstance(r, dict)]
    if isinstance(data, dict):
        for v in data.values():
            if isinstance(v, list) and v and isinstance(v[0], dict):
                return v
        return [data]
    return []


def _load_jsonl(path: Path) -> list[dict]:
    records: list[dict] = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                try:
                    obj = json.loads(line)
                    if isinstance(obj, dict):
                        records.append(obj)
                except json.JSONDecodeError:
                    pass
    return records


def _load_csv(path: Path, delimiter: str = ",") -> list[dict]:
    df = pd.read_csv(path, delimiter=delimiter, dtype=str, na_filter=False)
    return df.to_dict(orient="records")


def _load_parquet(path: Path) -> list[dict]:
    df = pd.read_parquet(path)
    return df.to_dict(orient="records")


def _load_yaml(path: Path) -> list[dict]:
    import yaml
    with open(path, encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if isinstance(data, list):
        return [r for r in data if isinstance(r, dict)]
    if isinstance(data, dict):
        for v in data.values():
            if isinstance(v, list) and v and isinstance(v[0], dict):
                return v
        return [data]
    return []


def _load_markdown_table(path: Path) -> list[dict]:
    """Extract tables from Markdown using a simple regex parser."""
    text = path.read_text(encoding="utf-8", errors="replace")
    tables: list[list[dict]] = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        if "|" in lines[i] and i + 1 < len(lines) and re.match(r"^\s*\|[\s\-:|]+\|\s*$", lines[i + 1]):
            headers = [h.strip() for h in lines[i].strip().strip("|").split("|")]
            i += 2  # skip separator
            rows: list[dict] = []
            while i < len(lines) and "|" in lines[i]:
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                row = {h: (cells[j] if j < len(cells) else "") for j, h in enumerate(headers)}
                rows.append(row)
                i += 1
            if rows:
                tables.append(rows)
        else:
            i += 1
    if tables:
        return max(tables, key=len)
    return []


def _load_guess(path: Path) -> list[dict]:
    """Try formats in order until one works."""
    text = path.read_text(encoding="utf-8", errors="replace")[:4096]
    text_stripped = text.lstrip()
    if text_stripped.startswith(("{", "[")):
        try:
            return _load_json(path)
        except Exception:
            pass
        try:
            return _load_jsonl(path)
        except Exception:
            pass
    if "," in text and "\n" in text:
        try:
            return _load_csv(path)
        except Exception:
            pass
    return []
