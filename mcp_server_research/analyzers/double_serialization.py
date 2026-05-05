"""Heuristic detection of double-serialization patterns.

Looks for functions that:
1. Make an HTTP call
2. Read the response as JSON/text
3. Wrap/return it in MCP content (TextContent, json.dumps, etc.)
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any

from ..constants import (
    DOUBLE_SERIAL_HTTP_CALL,
    DOUBLE_SERIAL_JSON_READ,
    DOUBLE_SERIAL_MCP_WRAP,
    PYTHON_EXTS,
)
from ..file_iter import iter_source_files


def analyze_double_serialization(repo_path: Path) -> dict[str, Any]:
    func_scores: list[float] = []
    signals: list[str] = []

    for f in iter_source_files(repo_path):
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue

        suffix = f.suffix
        if suffix in PYTHON_EXTS:
            func_scores.extend(_analyze_python_ast(text, f, signals))
        else:
            func_scores.extend(_analyze_regex(text, f, signals))

    if func_scores:
        score = round(max(func_scores), 4)
    else:
        score = 0.0

    return {
        "double_serialization_score": score,
        "double_serialization_signals": "; ".join(signals[:20]),
    }


def _analyze_python_ast(text: str, filepath: Path, signals: list[str]) -> list[float]:
    """Use AST to find functions with HTTP + JSON-read + MCP-wrap."""
    scores: list[float] = []
    try:
        tree = ast.parse(text, filename=str(filepath))
    except SyntaxError:
        return _analyze_regex(text, filepath, signals)

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        body_src = ast.get_source_segment(text, node)
        if not body_src:
            continue

        has_http = any(re.search(p, body_src) for p in DOUBLE_SERIAL_HTTP_CALL)
        has_json = any(re.search(p, body_src) for p in DOUBLE_SERIAL_JSON_READ)
        has_wrap = any(re.search(p, body_src) for p in DOUBLE_SERIAL_MCP_WRAP)

        parts = sum([has_http, has_json, has_wrap])
        if parts >= 2:
            sc = parts / 3.0
            scores.append(sc)
            signals.append(f"py:{node.name}(score={sc:.2f})")
    return scores


def _analyze_regex(text: str, filepath: Path, signals: list[str]) -> list[float]:
    """Fallback: scan entire file for co-occurrence of the three pattern groups."""
    has_http = any(re.search(p, text, re.MULTILINE) for p in DOUBLE_SERIAL_HTTP_CALL)
    has_json = any(re.search(p, text, re.MULTILINE) for p in DOUBLE_SERIAL_JSON_READ)
    has_wrap = any(re.search(p, text, re.MULTILINE) for p in DOUBLE_SERIAL_MCP_WRAP)

    parts = sum([has_http, has_json, has_wrap])
    if parts >= 2:
        sc = parts / 3.0
        signals.append(f"file:{filepath.name}(score={sc:.2f})")
        return [sc]
    return []


