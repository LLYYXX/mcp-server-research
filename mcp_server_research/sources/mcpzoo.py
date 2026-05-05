"""Load MCP server records from the MCPZoo dataset."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

from .loader import load_file, discover_metadata_files

logger = logging.getLogger(__name__)

_FIELD_MAP = {
    "github_url": "repo_url",
    "github": "repo_url",
    "repo": "repo_url",
    "url": "repo_url",
    "repository": "repo_url",
    "package_url": "package_url",
    "npm": "package_url",
    "pypi": "package_url",
    "homepage": "homepage_url",
    "title": "name",
    "server_name": "name",
    "star": "stars",
    "stargazers_count": "stars",
    "star_count": "stars",
    "primary_language": "language",
    "lang": "language",
    "desc": "description",
    "summary": "description",
    "status": "mcpzoo_status",
    "runnable": "mcpzoo_runnable",
    "interactable": "mcpzoo_interactable",
}

_SUBSET_KEYWORDS = {
    "collected": ["collected", "all", "raw"],
    "distinct": ["distinct", "unique", "dedup"],
    "runnable": ["runnable", "verified", "deployable"],
    "interactable": ["interactable", "interactive"],
}

_GITHUB_RE = re.compile(r"https?://github\.com/[\w.\-]+/[\w.\-]+", re.IGNORECASE)
_NPM_RE = re.compile(r"https?://(?:www\.)?npmjs\.com/package/([\w@/.\-]+)", re.IGNORECASE)
_PYPI_RE = re.compile(r"https?://pypi\.org/project/([\w.\-]+)", re.IGNORECASE)


def _try_resolve_repo_url(record: dict[str, Any]) -> str | None:
    """Attempt to infer a GitHub repo URL from package or homepage URLs."""
    for field in ("repo_url", "homepage_url", "package_url", "url"):
        val = str(record.get(field, "") or "")
        m = _GITHUB_RE.search(val)
        if m:
            return m.group(0)
    return None


def _detect_subset(path: Path) -> str:
    name = path.stem.lower()
    for subset, keywords in _SUBSET_KEYWORDS.items():
        if any(kw in name for kw in keywords):
            return subset
    return "unknown"


def _normalize(record: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in record.items():
        mapped = _FIELD_MAP.get(k.lower().strip(), k.lower().strip())
        if mapped not in out or not out[mapped]:
            out[mapped] = v

    if not out.get("repo_url"):
        resolved = _try_resolve_repo_url(out)
        if resolved:
            out["repo_url"] = resolved

    out.setdefault("source_datasets", "")
    ds = set(filter(None, str(out["source_datasets"]).split(";")))
    ds.add("mcpzoo")
    out["source_datasets"] = ";".join(sorted(ds))
    out["source_tier"] = "A"
    return out


def load_mcpzoo(
    directory: str | None = None,
    filepath: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Return (records, subset_counts)."""
    records: list[dict] = []
    subset_counts: dict[str, int] = {}

    if filepath:
        recs = load_file(Path(filepath))
        logger.info("MCPZoo: loaded %d records from %s", len(recs), filepath)
        records.extend(recs)

    if directory:
        d = Path(directory)
        if not d.is_dir():
            logger.warning("MCPZoo dir not found: %s", d)
        else:
            for f in discover_metadata_files(d):
                recs = load_file(f)
                if recs:
                    subset = _detect_subset(f)
                    subset_counts[subset] = subset_counts.get(subset, 0) + len(recs)
                    logger.info("MCPZoo: %d records from %s (subset=%s)", len(recs), f.name, subset)
                    for r in recs:
                        r["_mcpzoo_subset"] = subset
                    records.extend(recs)

    if not records:
        logger.info("MCPZoo: no data loaded (provide --mcpzoo-dir or --mcpzoo-file)")
        return [], {}

    return [_normalize(r) for r in records], subset_counts
