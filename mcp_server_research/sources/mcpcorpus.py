"""Load MCP server records from the MCPCorpus dataset."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from .loader import load_file, discover_metadata_files

logger = logging.getLogger(__name__)

_KNOWN_PATHS = [
    "Crawler/Servers/mcpso_servers_cleaned.json",
    "data/servers.json",
    "servers.json",
    "mcpcorpus_servers.json",
    "mcpcorpus.csv",
    "mcpcorpus.parquet",
]

_FIELD_MAP = {
    "github_url": "repo_url",
    "github": "repo_url",
    "repo": "repo_url",
    "url": "repo_url",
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
    "tag": "tags",
    "categories": "tags",
    "category": "tags",
}


def _normalize(record: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in record.items():
        mapped = _FIELD_MAP.get(k.lower().strip(), k.lower().strip())
        if mapped not in out or not out[mapped]:
            out[mapped] = v
    out.setdefault("source_datasets", "")
    ds = set(filter(None, str(out["source_datasets"]).split(";")))
    ds.add("mcpcorpus")
    out["source_datasets"] = ";".join(sorted(ds))
    out["source_tier"] = "A"
    return out


def load_mcpcorpus(
    directory: str | None = None,
    filepath: str | None = None,
) -> list[dict[str, Any]]:
    """Return a list of normalised server records from MCPCorpus."""
    records: list[dict] = []

    if filepath:
        records = load_file(Path(filepath))
        logger.info("MCPCorpus: loaded %d records from %s", len(records), filepath)

    if directory:
        d = Path(directory)
        if not d.is_dir():
            logger.warning("MCPCorpus dir not found: %s", d)
        else:
            for rel in _KNOWN_PATHS:
                p = d / rel
                if p.exists():
                    recs = load_file(p)
                    logger.info("MCPCorpus: loaded %d records from %s", len(recs), p)
                    records.extend(recs)
            if not records:
                for f in discover_metadata_files(d):
                    recs = load_file(f)
                    if recs:
                        logger.info("MCPCorpus: discovered %d records in %s", len(recs), f)
                        records.extend(recs)

    if not records:
        logger.info("MCPCorpus: no data loaded (provide --mcpcorpus-dir or --mcpcorpus-file)")
        return []

    return [_normalize(r) for r in records]
