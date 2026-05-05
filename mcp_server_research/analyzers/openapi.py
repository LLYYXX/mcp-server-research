"""Detect OpenAPI / Swagger usage in a repository."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..constants import (
    OPENAPI_FILE_GLOBS, SWAGGER_FILE_GLOBS,
    OPENAPI_KEYWORDS, OPENAPI_GENERATION_KEYWORDS,
)
from ..file_iter import iter_source_files


def analyze_openapi(repo_path: Path) -> dict[str, Any]:
    openapi_files = []
    for pattern in OPENAPI_FILE_GLOBS:
        openapi_files.extend(repo_path.glob(pattern))
    swagger_files = []
    for pattern in SWAGGER_FILE_GLOBS:
        swagger_files.extend(repo_path.glob(pattern))

    signals: list[str] = []
    keyword_hits: dict[str, int] = {}
    gen_hits: dict[str, int] = {}

    for f in iter_source_files(repo_path):
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        for kw in OPENAPI_KEYWORDS:
            if kw.lower() in text.lower():
                keyword_hits[kw] = keyword_hits.get(kw, 0) + 1
        for kw in OPENAPI_GENERATION_KEYWORDS:
            if kw.lower() in text.lower():
                gen_hits[kw] = gen_hits.get(kw, 0) + 1

    if openapi_files:
        signals.append(f"openapi_files({len(openapi_files)})")
    if swagger_files:
        signals.append(f"swagger_files({len(swagger_files)})")
    for kw, cnt in keyword_hits.items():
        signals.append(f"keyword:{kw}({cnt})")
    for kw, cnt in gen_hits.items():
        signals.append(f"gen:{kw}({cnt})")

    has_openapi = len(openapi_files) > 0
    has_swagger = len(swagger_files) > 0
    has_kw = len(keyword_hits) > 0
    has_swagger_kw = any("swagger" in k.lower() for k in keyword_hits)
    uses_gen = len(gen_hits) > 0

    score = 0
    if has_openapi:
        score += 3
    if has_swagger:
        score += 2
    if has_kw:
        score += 1
    if uses_gen:
        score += 3

    return {
        "has_openapi_file": has_openapi,
        "openapi_file_count": len(openapi_files),
        "has_swagger_file": has_swagger,
        "swagger_file_count": len(swagger_files),
        "has_openapi_keyword": has_kw,
        "has_swagger_keyword": has_swagger_kw,
        "uses_openapi_generation": uses_gen,
        "openapi_score": score,
        "openapi_signals": "; ".join(signals),
    }


